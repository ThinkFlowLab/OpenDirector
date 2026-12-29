import re
from uuid import uuid4

import pytest
from drama_fixtures import make_asset, make_shot, one_scene, state_ref
from opendirector.domain.creation.drama_l1_l5 import (
    ForeshadowingTag,
    L3Segment,
    ShotDialogueSpec,
    VideoCapabilityProfile,
    build_episode_trim_proposals,
    build_l1_constitution,
    clean_visual_entity_name,
    compile_clip_prompts,
    filter_structural_registry_props,
    lint_clean_room_prompt_leaks,
    plan_capability_clips,
    reconcile_clip_anchors,
    resolve_state_effective_shot_map,
    run_l5_gate_checklist,
    select_core_canvas_anchor_keys,
    should_admit_prop_to_registry,
)
from opendirector.domain.creation.drama_registry import DramaStyleSpec
from opendirector.domain.creation.drama_script import ExpectedSpokenLineSpec, Scene, Storyboard, auto_optimize_storyboard_timing

pytestmark = pytest.mark.cpu


def test_packing_preserves_all_shots_across_scene_boundaries():
    source_id = uuid4()
    fine_grained_sb = Storyboard(
        title='30镜细拆不强并验证',
        overview='验证细粒度子镜完整保留并由能力规划器打包。',
        assets=(
            make_asset('char_01', 'character', '米洛', description='灰衣观测员'),
            make_asset('scene_01', 'scene', '观星台', description='实景平台'),
        ),
        scenes=tuple(
            Scene(
                sceneId=f'1-{sc_i}',
                title=f'场 1-{sc_i}',
                shots=tuple(
                    make_shot(
                        f'1-{sc_i}-{sh_i:02d}', 2500, f'镜头 {sh_i}', source_id, 'L1',
                        shotKey=f's0{sc_i}_sh{sh_i:02d}', segmentId=f'1-{sc_i}-seg1', characterKeys=('char_01',),
                        sceneKey='scene_01', firstFrame=f'@scene_01 镜头 {sh_i}',
                        actionAndLanding=f'@char_01 动作 {sh_i}',
                        dialogue=f'第{sc_i}场第{sh_i}句台词' if sh_i % 3 == 0 else None,
                    )
                    for sh_i in range(1, 11)
                ),
            )
            for sc_i in range(1, 4)
        ),
    )
    assert sum(len(sc.shots) for sc in fine_grained_sb.scenes) == 30
    packed_30 = plan_capability_clips(
        fine_grained_sb,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys={'char_01', 'scene_01'},
    )
    assert 6 <= len(packed_30) <= 12
    assert sum(len(cp.shots) for cp in packed_30) == 30


@pytest.mark.parametrize('segments,expected', [(('a', 'b'), {'a', 'b'}), (('a', 'a'), set()), ((None, None), set())])
def test_repeated_labels_only_offer_unambiguous_trim_and_single_shot_actions(segments, expected):
    plan = one_scene(
        'Timing', 'Room', overview='Two beats', assets=(make_asset('char_01', 'character', 'Lin', revision=2),),
        shots=tuple(
            make_shot(number, duration, 'Beat', uuid4(), '1', segmentId=segment, shotKey=f's{i}_{number}',
                      dialogue=line, pinnedAssetRevisions={'char_01': 1})
            for i, segment in enumerate(segments)
            for number, duration, line in [('01', 8000, None), ('02', 1000, 'We will cross the river before dawn.')]
        ),
    )
    proposals = build_episode_trim_proposals(plan, target_sec=15, actual_sec=18)
    assert len({p.id for p in proposals}) == len(proposals) == len(expected)
    assert {p.segmentId for p in proposals} == expected
    issues = run_l5_gate_checklist(plan).items
    for code in ('l4_dialogue_speech_rate_overflow', 'l2_pinned_revision_stale'):
        hits = [it for it in issues if it.code == code and it.shotId == '02']
        assert len({it.id for it in hits}) == 2
        assert {it.segmentId for it in hits if it.actionKind} == expected


@pytest.mark.parametrize('sole_shot,new_beat', [(True, False), (False, True), (False, False)])
def test_trim_preserves_inferred_segments_and_required_citations(sole_shot, new_beat):
    source = uuid4()
    shots = tuple(make_shot(n, 7000, 'Beat', source, n if new_beat or n != '03' else '02')
                  for n in ('01', '02', '03'))
    groups = [('01',), ('02',), ('03',)] if sole_shot else [('01',), ('02', '03')]
    plan = one_scene(
        'Cut', 'Room', overview='Three shots', shots=shots, style=DramaStyleSpec(targetEpisodeDurationSec=15),
        l3Segments=tuple(L3Segment(id=ns[0], sceneId='1-1', sceneTitle='Room', event=ns[0], shotIds=ns) for ns in groups),
        expectedBeatSources=tuple(dict.fromkeys(sh.sources[0] for sh in shots)),
    )
    proposals = run_l5_gate_checklist(plan).trimProposals
    if sole_shot:
        assert [(p.segmentId, p.action) for p in proposals] == [(ns[0], 'tighten') for ns in groups]
    deleted = {n for p in proposals if p.action == 'delete' for n in p.shotNumbers}
    assert deleted == (set() if sole_shot or new_beat else {'03'})
    scene = plan.scenes[0].model_copy(update={'shots': tuple(sh for sh in shots if sh.number not in deleted)})
    report = run_l5_gate_checklist(plan.model_copy(update={'scenes': (scene,)}))
    assert not {'l3_event_uncovered', 'l4_source_beat_coverage'} & {it.code for it in report.items}
    assert all(sh.segmentId is None for sh in plan.scenes[0].shots)


def test_registration_uses_only_referenced_shots_with_repeated_numbers():
    def shot(key, segment, *refs):
        return make_shot('01', 4000, 'Beat', uuid4(), '1', shotKey=key, segmentId=segment, counterpartRefs=refs)

    def registration(*shots):
        plan = one_scene('Cast', 'Room', shots=shots, overview='Cast')
        issue, = [it for it in run_l5_gate_checklist(plan).items if it.code == 'l2_unregistered_asset_ref']
        return issue

    guest = '@unregistered:Guest'
    other = shot('other', 'b')
    keyed = registration(shot('left', 'a', guest), other, shot('right', 'c', guest))
    assert keyed.actionParams == {'name': 'Guest', 'shotKeys': ['left', 'right']}
    scoped = registration(shot(None, 'a', guest), other)
    assert scoped.segmentId == 'a' and scoped.actionParams['shotIds'] == ['01']
    ambiguous = registration(shot(None, None, guest), other)
    assert ambiguous.severity == 'blocker' and not ambiguous.actionKind and not ambiguous.actionParams


def test_episode_over_budget_reports_excess_and_trim_options():
    source_id = uuid4()
    over_sb = one_scene(
        '长对白豪门夜宴', '第1场 露台', scene_id='1-1',
        overview='3 场超预算测试',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', stylePrompt='', targetEpisodeDurationSec=60),
        assets=(
            make_asset('char_01', 'character', '陆泽', anchor='32岁西装男主'),
            make_asset('char_02', 'character', '苏晚', anchor='28岁礼服女主'),
            make_asset('scene_01', 'scene', '宴会露台', anchor='夜景露台'),
        ),
        l3Segments=(
            L3Segment(
                id='1-1-seg1', sceneId='1-1', sceneTitle='第1场 露台', function='conflict',
                event='陆泽与苏晚在露台对峙并陷入沉默', emotionCurve='克制 -> 决裂', budgetSec=60,
                shotIds=('1-1-01', '1-1-02', '1-1-03', '1-1-04'),
            ),
        ),
        shots=(
            make_shot(
                '1-1-01', 24000, '空镜1', source_id, 'L1', sceneKey='scene_01',
                environmentRef=state_ref('@scene_01'), shotSizeAndAngle='远景·俯拍', cameraMove='缓推',
                firstFrame='@scene_01 夜景栏杆定格', actionAndLanding='晚风吹动纱帘落定',
            ),
            make_shot(
                '1-1-02', 26000, '对白镜', source_id, 'L2', characterKeys=('char_01',),
                sceneKey='scene_01', subjectRefs=(state_ref('@char_01'),), environmentRef=state_ref('@scene_01'),
                shotSizeAndAngle='近景·平视', cameraMove='固定',
                firstFrame='@scene_01 栏杆边，@char_01 握杯凝视定格', actionAndLanding='@char_01 放下酒杯落定',
                speakerKey='char_01', dialogue='这份协议我不会签。',
            ),
            make_shot(
                '1-1-03', 18000, '反应镜A', source_id, 'L3', characterKeys=('char_02',),
                sceneKey='scene_01', subjectRefs=(state_ref('@char_02'),), environmentRef=state_ref('@scene_01'),
                shotSizeAndAngle='近景·过肩', cameraMove='缓推',
                firstFrame='@scene_01 灯影下，@char_02 垂眸定格', actionAndLanding='@char_02 攥紧手包落定',
            ),
            make_shot(
                '1-1-04', 16000, '反应镜B', source_id, 'L4', characterKeys=('char_02',),
                sceneKey='scene_01', subjectRefs=(state_ref('@char_02'),), environmentRef=state_ref('@scene_01'),
                shotSizeAndAngle='特写·侧面', cameraMove='固定',
                firstFrame='@scene_01 侧光中，@char_02 指尖微颤定格', actionAndLanding='@char_02 转身迈步落定',
            ),
        ),
    )
    l5_over = run_l5_gate_checklist(over_sb, locale='zh-CN')
    assert l5_over.targetDurationSec == 60
    assert l5_over.actualDurationSec == 84.0
    assert l5_over.episodeOverBudget is True
    assert l5_over.overBudgetPct == 40.0
    assert l5_over.excessSec == 24.0
    assert len(l5_over.trimProposals) >= 2
    assert any(it.code == 'l1_episode_duration_over_budget' for it in l5_over.items)


def test_trim_proposals_preserve_speech_floor_and_natural_duration():
    src_id = uuid4()
    assets = (
        make_asset(
            'char_01', 'character', '米洛', description='观测组长', anchor='短发男观测员', baseOutfit='灰色防风衣与护目镜',
            stateOutfits={'initial': '灰色防风衣与护目镜', 'lab_goggles_off': '摘下护目镜，灰色衬衣'},
        ),
        make_asset('char_02', 'character', '瑞雅', description='摄影师', anchor='卷发女摄影师', baseOutfit='蓝色夹克'),
        make_asset(
            'scene_01', 'scene', '观星台', description='圆形观星平台', spatialTopology='北面栏杆，中央望远镜',
            timeStates={'day': '夏日阳光', 'night': '暗红灯光'},
        ),
        make_asset('scene_02', 'scene', '校准室', description='环形校准室', spatialTopology='南面投影幕，中央投影台'),
        make_asset(
            'prop_01', 'prop', '长焦相机', description='银色相机',
            stateVariants={'initial': '镜头完好', 'cracked': '镜片微裂'},
        ),
    )

    expected_lines = (
        ExpectedSpokenLineSpec(segmentId='seg_001', locator='L2', speaker='米洛', line='第一轮观测开始前请把所有设备的时钟校准，尤其要核对山顶和海边两组相机的时间。'),
        ExpectedSpokenLineSpec(segmentId='seg_002', locator='L3', speaker='瑞雅', line='收到！'),
        ExpectedSpokenLineSpec(segmentId='seg_063', locator='L24', speaker='米洛', line='刚才收到北塔发来的照片，虽然有一块镜片已经开裂，但两条轨迹仍然可以看得很清楚。'),
        ExpectedSpokenLineSpec(segmentId='seg_066', locator='L26', speaker='瑞雅', line='收到！'),
    )

    l3_segments = (
        L3Segment(
            id='1-1-seg1', sceneId='1-1', sceneTitle='场1 观星台', function='conflict',
            event='米洛要求校准时间，瑞雅回应', emotionCurve='担忧->确认', budgetSec=16.0, shotIds=('1-1-01', '1-1-02'),
        ),
        L3Segment(
            id='2-1-seg1', sceneId='2-1', sceneTitle='场2 校准室', function='reversal',
            event='米洛报告结果，瑞雅再次回应', emotionCurve='疑惑->宽心', budgetSec=18.0, shotIds=('2-1-01', '2-1-02'),
        ),
    )

    over_budget_plan = Storyboard(
        title='跨场去噪与精简核验',
        overview='测试多状态无假告警与精简留白',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', stylePrompt='', targetEpisodeDurationSec=15),
        l1Constitution=build_l1_constitution(aspect_ratio='9:16', target_episode_duration_sec=15, locale='zh-CN'),
        assets=assets,
        l3Segments=l3_segments,
        expectedSpokenLines=expected_lines,
        scenes=(
            Scene(
                sceneId='1-1',
                title='场1 观星台',
                shots=(
                    make_shot(
                        '1-1-01', 16000, '米洛提醒校时', src_id, 'L2', shotKey='s1_01', segmentId='1-1-seg1',
                        characterKeys=('char_01',), sceneKey='scene_01', propKeys=('prop_01',),
                        subjectRefs=(state_ref('@char_01', stateKey='initial'),),
                        environmentRef=state_ref('@scene_01', stateKey='day'),
                        propStateRefs=(state_ref('@prop_01', stateKey='initial'),), shotSizeAndAngle='中近景·平视',
                        cameraMove='缓推', firstFrame='@scene_01 中央，@char_01 立于 @prop_01 旁定格',
                        actionAndLanding='@char_01 指向设备落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_01', speakerLabel='米洛', deliveryMode='on_screen',
                            line='第一轮观测开始前请把所有设备的时钟校准，尤其要核对山顶和海边两组相机的时间。',
                        ),
                    ),
                    make_shot(
                        '1-1-02', 8000, '瑞雅回应', src_id, 'L3', shotKey='s1_02', segmentId='1-1-seg1',
                        characterKeys=('char_02',), sceneKey='scene_01', subjectRefs=(state_ref('@char_02'),),
                        environmentRef=state_ref('@scene_01', stateKey='day'), shotSizeAndAngle='近景·仰拍',
                        cameraMove='急推', firstFrame='@scene_01 栏杆边，@char_02 举起手定格',
                        actionAndLanding='@char_02 点头落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_02', speakerLabel='瑞雅', deliveryMode='on_screen', line='收到！',
                        ),
                    ),
                ),
            ),
            Scene(
                sceneId='2-1',
                title='场2 校准室',
                shots=(
                    make_shot(
                        '2-1-01', 18000, '米洛报告观测结果', src_id, 'L24', shotKey='s2_01', segmentId='2-1-seg1',
                        characterKeys=('char_01',), sceneKey='scene_02',
                        subjectRefs=(state_ref('@char_01', stateKey='lab_goggles_off'),),
                        environmentRef=state_ref('@scene_02'), shotSizeAndAngle='中景·侧面', cameraMove='固定',
                        firstFrame='@scene_02 投影幕前，@char_01 举起照片定格', actionAndLanding='@char_01 放下照片落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_01', speakerLabel='米洛', deliveryMode='on_screen',
                            line='刚才收到北塔发来的照片，虽然有一块镜片已经开裂，但两条轨迹仍然可以看得很清楚。',
                        ),
                    ),
                    make_shot(
                        '2-1-02', 8500, '瑞雅再次回应', src_id, 'L26', shotKey='s2_02', segmentId='2-1-seg1',
                        characterKeys=('char_02',), sceneKey='scene_02', propKeys=('prop_01',),
                        subjectRefs=(state_ref('@char_02'),), environmentRef=state_ref('@scene_02'),
                        propStateRefs=(state_ref('@prop_01', stateKey='cracked'),), shotSizeAndAngle='特写·正面',
                        cameraMove='缓推', firstFrame='@scene_02 门口，@char_02 检查 @prop_01 定格',
                        actionAndLanding='@char_02 迈步上前落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_02', speakerLabel='瑞雅', deliveryMode='on_screen', line='收到！',
                        ),
                    ),
                ),
            ),
        ),
    )

    l5 = run_l5_gate_checklist(over_budget_plan, locale='zh-CN')
    issue_codes = {it.code for it in l5.items}

    assert 'l2_state_transition_audit' not in issue_codes
    assert 'l4_fast_cut_model_trim_notice' not in issue_codes
    assert 'l4_dialogue_order_inverted' not in issue_codes

    for it in l5.items:
        assert not re.search(r'\bseg_\d+\b', it.message), it.message
        assert '1-1-seg1' not in it.message and '2-1-seg1' not in it.message
        assert '@char_' not in it.message and '@scene_' not in it.message and '@prop_' not in it.message
        assert 'lab_goggles_off' not in it.message and 'initial' not in it.message
        assert 'firstFrame' not in it.message and 'actionAndLanding' not in it.message

    assert l5.episodeOverBudget is True
    assert l5.spokenDialogueFloorSec > 15.0
    assert l5.totalTightenableSec >= 15.0
    over_issue = next(it for it in l5.items if it.code == 'l1_episode_duration_over_budget')
    assert '原句台词与基本动作底线共需约' in over_issue.message

    tighten_by_shot = {
        p.shotNumbers[0]: p.targetDurationMs
        for p in l5.trimProposals
        if p.action == 'tighten' and len(p.shotNumbers) == 1 and p.targetDurationMs is not None
    }
    assert len(tighten_by_shot) == 4
    tightened_scenes = tuple(
        sc.model_copy(
            update={
                'shots': tuple(
                    sh.model_copy(update={'durationMs': tighten_by_shot.get(sh.number, sh.durationMs)})
                    for sh in sc.shots
                )
            }
        )
        for sc in over_budget_plan.scenes
    )
    tightened_plan = over_budget_plan.model_copy(update={'scenes': tightened_scenes})
    l5_after_tighten = run_l5_gate_checklist(tightened_plan, locale='zh-CN')
    assert l5_after_tighten.actualDurationSec < l5.actualDurationSec
    assert l5_after_tighten.speechOverflowShotIds == ()
    assert l5_after_tighten.totalTightenableSec == 0.0

    capped_natural_scenes = tuple(
        sc.model_copy(update={'shots': tuple(sh.model_copy(update={'durationMs': min(15000, sh.durationMs)}) for sh in sc.shots)})
        for sc in tightened_plan.scenes
    )
    natural_l1 = build_l1_constitution(aspect_ratio='9:16', target_episode_duration_sec=0, locale='zh-CN')
    assert '自然时长' in natural_l1.compiledText
    natural_plan = tightened_plan.model_copy(
        update={
            'scenes': capped_natural_scenes,
            'style': DramaStyleSpec(aspectRatio='9:16', stylePreset='none', stylePrompt='', targetEpisodeDurationSec=0),
            'l1Constitution': natural_l1,
        }
    )
    l5_natural = run_l5_gate_checklist(natural_plan, locale='zh-CN')
    assert l5_natural.targetDurationSec == 0
    assert l5_natural.episodeOverBudget is False
    assert l5_natural.trimProposals == ()
    assert l5_natural.warningCount == 0
    assert l5_natural.qualityPassed is True


def test_registry_keeps_story_relevant_props_and_replaces_discarded_asset_tokens():
    doc_id = uuid4()
    raw_assets = (
        make_asset(
            'char_01', 'character', '护工', description='45岁夜班男护工，深蓝工作服，左眉一道浅疤',
            anchor='45岁东亚男性，左眉浅疤，寸头', baseOutfit='深蓝工作服',
        ),
        make_asset(
            'char_02', 'character', '护士', description='30岁急诊女护士，浅青洗手衣，马尾利落',
            anchor='30岁女性，高马尾，冷白肤色', baseOutfit='浅青色洗手衣',
        ),
        make_asset(
            'scene_01', 'scene', '值班监控室', description='四面监视屏泛冷蓝光，中央长桌摆着值班登记簿',
            anchor='四面监视屏冷蓝光监控室', spatialTopology='左门右窗，中央长桌',
        ),
        make_asset(
            'prop_cup', 'prop', '水杯', description='透明玻璃水杯，杯沿留有半枚暗红口红印', anchor='透明玻璃水杯',
            stateVariants={'initial': '满水透明玻璃杯', '1-1-03+': '水已倒空、杯沿露出暗红口红印'},
        ),
        make_asset('prop_wipe', 'prop', '清洁纸巾', description='印有急诊科批号的铝箔包装清洁纸巾', anchor='银色铝箔包装清洁纸巾'),
        make_asset(
            'prop_bin', 'prop', '回收箱', description='桌下灰黑色脚踏回收箱，箱沿卡着撕碎的值班签条', anchor='灰黑色脚踏回收箱',
            isPlotCritical=True,
        ),
        make_asset('prop_kiosk', 'prop', '路边旧报亭', description='窗外一闪而过的铁皮旧报亭', anchor='绿色铁皮旧报亭'),
    )

    raw_scenes = (
        Scene(
            sceneId='1-1',
            title='第一场 值班监控室',
            shots=(
                make_shot(
                    '1-1-01', 3000, '护工走进监控室，顺手把水杯放在桌角，手肘擦过桌上的清洁纸巾。', doc_id, 'L1',
                    shotKey='s01_sh001', characterKeys=('char_01',), sceneKey='scene_01',
                    propKeys=('prop_cup', 'prop_wipe', 'prop_kiosk'), shotSizeAndAngle='中景·正面平视',
                    cameraMove='固定', subjectRefs=(state_ref('@char_01'),), environmentRef=state_ref('@scene_01'),
                    propStateRefs=(state_ref('@prop_cup', stateKey='initial'), state_ref('@prop_wipe'), state_ref('@prop_kiosk')),
                    firstFrame='@scene_01内，窗外可见@prop_kiosk，@char_01站在长桌右侧，手握@prop_cup，桌角摆着@prop_wipe。',
                    actionAndLanding='@char_01放下@prop_cup，手肘轻碰@prop_wipe滑至桌沿。',
                    foreshadowingTag=ForeshadowingTag(role='plant', pairId='dna-wipe'), tensionIntensity=3,
                    segmentArchetype='establish',
                ),
                make_shot(
                    '1-1-02', 3500, '护士推门质问护工水杯里的残留物。', doc_id, 'L2', shotKey='s01_sh002',
                    characterKeys=('char_02', 'char_01'), sceneKey='scene_01', propKeys=('prop_cup', 'prop_bin'),
                    speakerKey='char_02', dialogue='这只水杯和回收箱里的签条，你打算怎么解释？',
                    shotSizeAndAngle='近景·越肩平视', cameraMove='固定', subjectRefs=(state_ref('@char_02'),),
                    counterpartRefs=('@char_01',), environmentRef=state_ref('@scene_01'),
                    propStateRefs=(state_ref('@prop_cup'), state_ref('@prop_bin')),
                    firstFrame='@char_02站在桌左紧盯@prop_cup，桌下露着@prop_bin。',
                    actionAndLanding='@char_02指尖敲向桌面，逼视@char_01。',
                    dialogueSpec=ShotDialogueSpec(
                        speakerRef='@char_02', speakerLabel='护士', emotionTone='冷静质问',
                        deliveryMode='on_screen', line='护士：“这只水杯和回收箱里的签条，你打算怎么解释？”',
                    ),
                    tensionIntensity=6, segmentArchetype='clash',
                ),
                make_shot(
                    '1-1-03', 3000, '特写清洁纸巾被护工攥进掌心，水杯口红印暴露。', doc_id, 'L3', shotKey='s01_sh003',
                    characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                    propKeys=('prop_cup', 'prop_wipe'), speakerKey='char_01', shotSizeAndAngle='特写·桌面斜俯',
                    cameraMove='从杯沿移焦至攥紧的手指', subjectRefs=(state_ref('@char_01'),),
                    environmentRef=state_ref('@scene_01'),
                    propStateRefs=(state_ref('@prop_cup', stateKey='1-1-03+'), state_ref('@prop_wipe')),
                    firstFrame='@prop_cup杯沿露出暗红印记，旁边是铝箔@prop_wipe。',
                    actionAndLanding='@char_01五指收拢将@prop_wipe死死攥进掌心。',
                    speech=ShotDialogueSpec(
                        speakerRef='@char_01', speakerLabel='护工', emotionTone='低沉压抑',
                        deliveryMode='off_screen', isContinuation=True, line='你来晚了半小时。',
                    ),
                    foreshadowingTag=ForeshadowingTag(role='payoff', pairId='dna-wipe'), tensionIntensity=9,
                    segmentArchetype='climax',
                ),
            ),
        ),
    )

    assert should_admit_prop_to_registry(raw_assets[3], raw_scenes) is True
    assert should_admit_prop_to_registry(raw_assets[4], raw_scenes) is True
    assert should_admit_prop_to_registry(raw_assets[5], raw_scenes) is True
    assert should_admit_prop_to_registry(raw_assets[6], raw_scenes) is False

    kept_assets, cleaned_scenes = filter_structural_registry_props(raw_assets, raw_scenes)
    kept_names = {a.name for a in kept_assets}
    assert {'护工', '护士', '值班监控室', '水杯', '清洁纸巾', '回收箱'} == kept_names
    assert '路边旧报亭' not in kept_names

    assert '@prop_kiosk' not in (cleaned_scenes[0].shots[0].firstFrame or '')
    assert '路边旧报亭' in (cleaned_scenes[0].shots[0].firstFrame or '')

    sb = Storyboard(
        title='零点监控室',
        overview='急诊护士追查监控室水杯与纸巾线索。',
        visualMotifPolarity='冷蓝电子屏硬光 → 暗红玻璃反光',
        assets=kept_assets,
        scenes=cleaned_scenes,
    )

    core_keys = select_core_canvas_anchor_keys(sb)
    assert {'char_01', 'char_02', 'scene_01'} <= core_keys

    clips = plan_capability_clips(
        sb,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys=core_keys,
    )
    assert len(clips) == 1 and clips[0].isPackedMultiShot is True
    compiled = compile_clip_prompts(sb, clips[0], locale='zh-CN')
    assert '水杯' in compiled.videoPrompt
    assert '清洁纸巾' in compiled.videoPrompt
    assert '回收箱' in compiled.videoPrompt

    assert '护士：“护士：' not in compiled.videoPrompt
    assert not re.search(r'@(?:char|scene|prop)_', compiled.videoPrompt)
    assert lint_clean_room_prompt_leaks(compiled.videoPrompt) == ()


def test_packed_clips_preserve_ensemble_state_transitions_and_dialogue():
    assert clean_visual_entity_name('场 1-1 内 夜 星图校准室', kind='scene') == '星图校准室'
    assert clean_visual_entity_name('Scene 2-1 INT. NIGHT Projection Room', kind='scene') == 'Projection Room'

    doc_id = uuid4()
    assets = (
        make_asset(
            'scene_01', 'scene', '场 1-1 内 夜 星图校准室', anchor='圆形校准室，天窗外星光明亮',
            spatialTopology='北侧投影幕，中央圆台，东侧是设备柜', baseStateLabel='基础场景',
            timeStates={'default': '深夜天窗开启，星光和蓝色投影交织'},
        ),
        make_asset(
            'char_01', 'character', '米洛', anchor='35岁男观测员，方脸短发', baseOutfit='灰色防风衣与护目镜',
            baseStateLabel='灰色防风衣态',
        ),
        make_asset(
            'char_02', 'character', '瑞雅', anchor='29岁女摄影师，黑色短发', baseOutfit='蓝色夹克与运动裤',
            baseStateLabel='蓝色夹克常态',
        ),
        make_asset(
            'char_03', 'character', '蓝衣志愿者们', anchor='统一蓝色工作服与白鞋的多名志愿者', baseOutfit='统一蓝色工作服',
            baseStateLabel='统一蓝色工作服态', isEnsemble=True,
        ),
        make_asset(
            'prop_01', 'prop', '手绘星图', anchor='标有星轨的方形星图', baseStateLabel='完好初态',
            stateVariants={'initial': '卷起放在瑞雅手边', 'gripped': '右上角被图夹夹住向外翘起', 'fallen': '滑落桌面盖住键盘'},
            stateEffectiveShots={'gripped': '1-1-06', 'fallen': '1-1-07'}, isPlotCritical=True,
        ),
    )

    shots = (
        make_shot(
            '1-1-01', 3000, '全景推入校准室，蓝衣志愿者们架好相机', doc_id, 'L1', shotKey='j01', beatGroupId='1-1-clip1',
            characterKeys=('char_03',), sceneKey='scene_01', shotSizeAndAngle='远景→中景·高机位俯拍',
            cameraMove='自天窗斜向下摇推至圆台', blockingPosition='中央圆台两侧（画内中景），投影幕上方（画内后景高处）',
            facingDirection='面向中央圆台，前后错开', subjectRefs=(state_ref('@char_03'),),
            environmentRef=state_ref('@scene_01'), lighting='天窗星光与浅蓝投影交织', firstFrame='@char_03 们 展开脚架',
            actionAndLanding='@char_03 装好相机',
            shotProse='天窗外星光闪烁，镜头自高处斜摇推入 @scene_01 中央圆台，@char_03 们 展开脚架装好相机',
            soundAndEdit='投影仪低鸣，脚架卡扣轻响', tensionIntensity=5,
        ),
        make_shot(
            '1-1-02', 3000, '米洛走向圆台查看坐标', doc_id, 'L2', shotKey='j02', beatGroupId='1-1-clip1',
            characterKeys=('char_01',), sceneKey='scene_01', shotSizeAndAngle='中景·低角度仰拍',
            cameraMove='沿台面匀速缓推', subjectRefs=(state_ref('@char_01'),), environmentRef=state_ref('@scene_01'),
            firstFrame='@char_01 走向圆台', actionAndLanding='@char_01 边迈步边核对坐标', soundAndEdit='脚步声与纸张翻动声',
            tensionIntensity=6,
        ),
        make_shot(
            '1-1-03', 3000, '瑞雅取出手绘星图', doc_id, 'L3', shotKey='j03', beatGroupId='1-1-clip1',
            characterKeys=('char_02', 'char_03'), sceneKey='scene_01', propKeys=('prop_01',),
            shotSizeAndAngle='中近景·平视', cameraMove='固定', subjectRefs=(state_ref('@char_02'),),
            counterpartRefs=('@char_03',), environmentRef=state_ref('@scene_01'),
            propStateRefs=(state_ref('@prop_01', stateKey='initial'),), firstFrame='@char_02 俯身取出 @prop_01',
            actionAndLanding='@char_02 抬头望向投影幕', soundAndEdit='纸张展开声', tensionIntensity=7,
        ),
        make_shot(
            '1-1-04', 5000, '米洛一口气分配任务', doc_id, 'L4', shotKey='j04', beatGroupId='1-1-clip1',
            characterKeys=('char_01', 'char_03'), sceneKey='scene_01', speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01', speakerLabel='米洛', emotionTone='沉稳坚定', deliveryMode='on_screen',
                line='云层散了。趁月亮没升，把北面所有的相机全部调到同一个方向。',
            ),
            shotSizeAndAngle='近景·微仰', cameraMove='固定', subjectRefs=(state_ref('@char_01'),),
            counterpartRefs=('@char_03',), environmentRef=state_ref('@scene_01'), firstFrame='@char_01 站在圆台旁注视屏幕',
            actionAndLanding='@char_01 指向窗外提醒众人', soundAndEdit='设备启动提示音', tensionIntensity=7,
        ),

        make_shot(
            '1-1-05', 5000, '瑞雅提醒前半句', doc_id, 'L5', shotKey='j05', characterKeys=('char_02', 'char_01'),
            sceneKey='scene_01', propKeys=('prop_01',), speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', speakerLabel='瑞雅', emotionTone='专注提醒', deliveryMode='on_screen',
                line='等投影仪打开的时候，请把这张星图，',
            ),
            shotSizeAndAngle='中近景·平视', cameraMove='固定', subjectRefs=(state_ref('@char_02'),),
            counterpartRefs=('@char_01',), environmentRef=state_ref('@scene_01'),
            propStateRefs=(state_ref('@prop_01', stateKey='initial'),), firstFrame='@char_02 摊开 @prop_01 沿边对齐',
            actionAndLanding='@char_02 点头示意 @char_01', tensionIntensity=8,
        ),
        make_shot(
            '1-1-06', 4500, '米洛夹住星图，画外瑞雅的提醒中断', doc_id, 'L6', shotKey='j06',
            characterKeys=('char_01', 'char_02'), sceneKey='scene_01', propKeys=('prop_01',),
            speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', speakerLabel='瑞雅', emotionTone='担心偏移', deliveryMode='off_screen',
                isContinuation=True, line='对准右上角的那个小三角形！要是对不上——',
            ),
            shotSizeAndAngle='特写·低角度', cameraMove='固定', subjectRefs=(state_ref('@char_01'),),
            counterpartRefs=('@char_02',), environmentRef=state_ref('@scene_01'),
            propStateRefs=(state_ref('@prop_01', stateKey='gripped'),), firstFrame='@char_01 伸手拿起图夹',
            actionAndLanding='@char_01 用图夹夹住 @prop_01 翘起的一角', soundAndEdit='图夹闭合声', tensionIntensity=9,
        ),
        make_shot(
            '1-1-07', 4500, '星图滑落，米洛提示记录', doc_id, 'L7', shotKey='j07',
            characterKeys=('char_01', 'char_02'), sceneKey='scene_01', propKeys=('prop_01',),
            speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01', speakerLabel='米洛', emotionTone='兴奋', deliveryMode='off_screen',
                line='光点重合了，快把坐标记下。',
            ),
            shotSizeAndAngle='特写·俯拍', cameraMove='固定', environmentRef=state_ref('@scene_01'),
            propStateRefs=(state_ref('@prop_01', stateKey='fallen'),), firstFrame='@prop_01 滑落到键盘上',
            actionAndLanding='@char_01 手指停在星图左侧定格', tensionIntensity=8,
        ),
    )

    sb = one_scene(
        '星图校准', '场 1-1 内 夜 星图校准室', scene_id='1-1',
        overview='米洛和瑞雅尝试将星图与投影对齐。',
        assets=assets,
        shots=shots,
    )

    opt_sb, opt_meta = auto_optimize_storyboard_timing(sb, max_clip_duration_ms=15000)
    assert opt_meta['splitShotCount'] == 0
    assert len(opt_sb.scenes[0].shots) == 7

    core_keys = select_core_canvas_anchor_keys(opt_sb)
    assert {'char_01', 'char_02', 'char_03', 'scene_01'} <= core_keys

    long_cap = VideoCapabilityProfile(
        minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True,
    )
    clips_long = plan_capability_clips(opt_sb, long_cap, available_anchor_keys=core_keys)
    assert len(clips_long) == 2
    assert clips_long[0].subShotNumbers == ('1-1-01', '1-1-02', '1-1-03', '1-1-04')
    assert clips_long[0].durationMs == 14000
    assert clips_long[1].subShotNumbers == ('1-1-05', '1-1-06', '1-1-07')

    assert all(not (cp.shots[0].dialogueSpec and cp.shots[0].dialogueSpec.isContinuation) for cp in clips_long)

    recon = reconcile_clip_anchors(opt_sb, clips_long)
    assert recon.ready is False
    assert 'char_03' in {m.assetKey for m in recon.missingAnchors}

    eff_map = resolve_state_effective_shot_map(opt_sb)
    assert eff_map[('prop_01', 'gripped')] == (1, 1, 6, '')
    assert eff_map[('prop_01', 'fallen')] == (1, 1, 7, '')

    c1 = compile_clip_prompts(opt_sb, clips_long[0], locale='zh-CN')
    c2 = compile_clip_prompts(opt_sb, clips_long[1], locale='zh-CN')

    assert '@星图校准室-基础场景' in c1.l2Block
    assert '@场 1-1' not in c1.videoPrompt and '@场 1-1' not in c2.videoPrompt
    assert '@米洛-灰色防风衣态' in c1.l2Block
    assert '@蓝衣志愿者们-统一蓝色工作服态' in c1.l2Block
    assert '@手绘星图-完好初态' in c1.l2Block

    assert '@手绘星图-完好初态' in c2.l2Block
    assert '图夹夹住' not in c2.l2Block and '滑落桌面' not in c2.l2Block

    assert '蓝衣志愿者们 们' not in c1.videoPrompt and '蓝衣志愿者们们' not in c1.videoPrompt
    assert '米洛 走向圆台；米洛' not in c1.videoPrompt
    assert '禁 BGM、禁字幕；' in c1.l5RulesBlock
    assert lint_clean_room_prompt_leaks(c1.videoPrompt) == ()
    assert lint_clean_room_prompt_leaks(c2.videoPrompt) == ()

    short_cap = VideoCapabilityProfile(
        minDurationMs=3000, maxDurationMs=5000, maxReferenceImages=2, directReferenceVideo=False,
    )
    clips_short = plan_capability_clips(opt_sb, short_cap, available_anchor_keys=core_keys)
    assert len(clips_short) == 7
    assert all(not cp.isPackedMultiShot for cp in clips_short)

    bad_shots = list(opt_sb.scenes[0].shots)
    bad_shots[2] = bad_shots[2].model_copy(
        update={'propStateRefs': (state_ref('@prop_01', stateKey='gripped'),)}
    )
    bad_sb = opt_sb.model_copy(update={'scenes': (opt_sb.scenes[0].model_copy(update={'shots': tuple(bad_shots)}),)})
    bad_l5 = run_l5_gate_checklist(bad_sb, locale='zh-CN')
    assert any(it.code == 'l5_premature_state_leak' and it.severity == 'blocker' for it in bad_l5.items)


def test_rhythm_checks_close_each_run_once_at_a_cut_and_at_the_end():
    source = uuid4()
    shots = [
        make_shot(str(i), 3500 if i != 6 else 5000, 'Move', source, f'L{i}',
                  shotSize='wide' if i != 6 else 'medium', firstFrame='Still', actionAndLanding='Move')
        for i in range(1, 12)
    ]
    issues = run_l5_gate_checklist(one_scene('Film', 'Field', shots=shots, overview='Walk')).items
    for code in ('l4_same_shot_size_run', 'l4_uniform_ppt_pacing'):
        assert [issue.shotId for issue in issues if issue.code == code] == ['1', '7']
