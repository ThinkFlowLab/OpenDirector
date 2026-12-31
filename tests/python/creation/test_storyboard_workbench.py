from uuid import UUID, uuid4, uuid5

import pytest
from drama_fixtures import (
    import_project_file,
    make_asset,
    make_shot,
    one_scene,
    png_bytes,
    send,
    state_ref,
)
from opendirector.domain.creation.assets import AssetRef
from opendirector.domain.creation.base import CanvasItemVersion, Point, digest
from opendirector.domain.creation.canvas import EditorBinding, EditorRef, SubjectCanvasItem
from opendirector.domain.creation.drama_canvas_projector import (
    _adapt_video_parameters,
    confirmed_storyboard,
    prepare_storyboard,
    resolve_default_video_resolution,
    resolve_video_shot_frame_binding,
    storyboard_diff,
    storyboard_placement_mode,
)
from opendirector.domain.creation.drama_diagnostics import (
    run_l5_gate_checklist,
    verify_draft_artifact_readback,
    verify_place_artifact_readback,
)
from opendirector.domain.creation.drama_registry import DramaStyleSpec
from opendirector.domain.creation.drama_script import (
    ShotChange,
    ShotDialogueSpec,
    StoryboardRevision,
    estimate_dialogue_duration_ms,
)
from opendirector.domain.creation.editors import SubjectData, SubjectDocument
from opendirector.domain.creation.generation import PinnedReference
from test_creation_canvas_service import make_project_case

pytestmark = pytest.mark.cpu


def test_text_only_backward_compatibility_and_timing_warnings(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    script_asset = import_project_file(
        store, pid, session, 'ep01.md',
        '# 雨夜重逢\n第一场 天台\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？\n'.encode('utf-8'),
    )

    legacy_plan = one_scene(
        '雨夜重逢', '第一场 天台',
        overview='天台对峙开场。',
        shots=(
            make_shot(
                '01', 2000,
                '画面：雨水顺着伞骨滑落\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？',
                script_asset.id, 'L3',
            ),
            make_shot(
                '02', 1500,
                'Visual: Close-up on pocket watch.\n'
                'Gu Shen: Nobody leaves this rooftop tonight until every secret is finally laid bare on the table.',
                script_asset.id, 'L2',
            ),
        ),
    )

    snapshot_before = store.snapshot(pid)
    direct_batch, direct_preview = prepare_storyboard(snapshot_before, legacy_plan)
    assert store.snapshot(pid) == snapshot_before
    assert direct_preview['version'] == str(uuid5(pid, digest(direct_batch)))
    assert 'mode' not in direct_preview

    warnings = direct_preview['timingWarnings']
    assert len(warnings) == 2
    assert warnings[0]['shotIndex'] == 1 and warnings[0]['recommendedDurationMs'] > 2000
    assert warnings[0]['estimatedDurationMs'] == estimate_dialogue_duration_ms(
        '你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？'
    )
    assert warnings[1]['shotIndex'] == 2 and warnings[1]['recommendedDurationMs'] > 1500

@pytest.mark.parametrize(('first', 'second'), [
    (None, 'shot_001_01'),
    ('k' * 96 + '_alpha', 'k' * 96 + '_beta'),
])
def test_shot_key_collisions_after_defaulting_or_truncation(first, second):
    source = uuid4()
    with pytest.raises(ValueError, match='shotKey'):
        one_scene('Collision', 'A', overview='Test', shots=(
            make_shot('01', 2000, 'A', source, 'L1', shotKey=first),
            make_shot('02', 2000, 'B', source, 'L2', shotKey=second),
        ))



def test_packed_shot_ids_are_preserved_when_too_long_for_canvas_tags(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'source.md', b'A tide approaches.')
    keys = [str(uuid4()) for _ in range(3)]
    shots = tuple(make_shot(k, 2500, 'The tide rises.', src.id, 'L1', shotKey=k, beatGroupId='a') for k in keys)
    plan = one_scene('Tide', 'Beach', shots=shots, overview='On the shore.')
    batch, preview = prepare_storyboard(store.snapshot(pid), plan, mode='progressive_workflow')
    clip, = preview['clipPlans']
    assert clip['subShotKeys'] == clip['subShotNumbers'] == keys
    image, = (op.payload.item for op in batch.payload.operations if op.type == 'canvas.createGeneration')
    assert 'drama-packed:1' in image.tags
    assert not any(tag.startswith(('drama-subshots:', 'drama-subshot-nums:')) for tag in image.tags)


def test_draft_readback_detects_dialogue_binding_and_per_shot_duration_drift(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'script.md', b'Lin speaks to Zhou.')
    plan = one_scene(
        'Signal',
        'Scene 1',
        scene_id='1-1',
        overview='Two characters in a room.',
        assets=(
            make_asset('char_01', 'character', 'Lin', description='Lead investigator'),
            make_asset('char_02', 'character', 'Zhou', description='Partner'),
            make_asset('scene_01', 'scene', 'Control Room', description='Blue console room'),
        ),
        shots=(
            make_shot(
                '1-1-01',
                3000,
                'Lin checks the panel.',
                src.id,
                'L1',
                characterKeys=('char_01',),
                sceneKey='scene_01',
                speakerKey='char_01',
                subjectRefs=(state_ref('@char_01'),),
                environmentRef=state_ref('@scene_01'),
                firstFrame='@scene_01 medium shot of @char_01 standing by the panel.',
                actionAndLanding='@char_01 presses the blue switch.',
                speech=ShotDialogueSpec(speakerRef='@char_01', speakerLabel='Lin', line='Hold the line.'),
            ),
            make_shot(
                '1-1-02',
                3000,
                'Zhou watches the door.',
                src.id,
                'L2',
                characterKeys=('char_02',),
                sceneKey='scene_01',
                speakerKey='char_02',
                subjectRefs=(state_ref('@char_02'),),
                environmentRef=state_ref('@scene_01'),
                firstFrame='@scene_01 close-up of @char_02 by the doorway.',
                actionAndLanding='@char_02 turns toward the corridor.',
                speech=ShotDialogueSpec(speakerRef='@char_02', speakerLabel='Zhou', line='Someone is coming.'),
            ),
        ),
    )
    snap = store.snapshot(pid)
    clean_report = verify_draft_artifact_readback(
        plan,
        plan,
        snap,
        expected_source_asset_ids=(src.id,),
        locale='en-US',
    )
    assert clean_report.passed is True

    mutated_line_shot = plan.scenes[0].shots[0].model_copy(
        update={
            'dialogueSpec': ShotDialogueSpec(speakerRef='@char_01', speakerLabel='Lin', line='Cut the power.'),
        }
    )
    mutated_line_plan = plan.model_copy(
        update={'scenes': (plan.scenes[0].model_copy(update={'shots': (mutated_line_shot, plan.scenes[0].shots[1])}),)}
    )
    line_report = verify_draft_artifact_readback(plan, mutated_line_plan, snap, locale='en-US')
    assert line_report.passed is False
    assert any(d.code == 'draft_shot_fields_mismatch' and 'dialogueSpec' in (d.expected or '') for d in line_report.discrepancies)

    mutated_binding_shot = plan.scenes[0].shots[0].model_copy(
        update={
            'characterKeys': ('char_02',),
            'speakerKey': 'char_02',
            'subjectRefs': (state_ref('@char_02'),),
        }
    )
    mutated_binding_plan = plan.model_copy(
        update={'scenes': (plan.scenes[0].model_copy(update={'shots': (mutated_binding_shot, plan.scenes[0].shots[1])}),)}
    )
    binding_report = verify_draft_artifact_readback(plan, mutated_binding_plan, snap, locale='en-US')
    assert binding_report.passed is False
    assert any(d.code == 'draft_shot_fields_mismatch' for d in binding_report.discrepancies)

    swapped_dur_plan = plan.model_copy(
        update={
            'scenes': (
                plan.scenes[0].model_copy(
                    update={
                        'shots': (
                            plan.scenes[0].shots[0].model_copy(update={'durationMs': 2000}),
                            plan.scenes[0].shots[1].model_copy(update={'durationMs': 4000}),
                        )
                    }
                ),
            )
        }
    )
    dur_report = verify_draft_artifact_readback(plan, swapped_dur_plan, snap, locale='en-US')
    assert dur_report.passed is False
    assert any(d.code == 'draft_shot_fields_mismatch' and 'durationMs' in (d.expected or '') for d in dur_report.discrepancies)


def test_locked_subject_pinned_source_version_direct_video_mode_and_place_readback(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'episode.md', b'Lin enters the room.')
    ref_img = import_project_file(store, pid, session, 'lin.png', png_bytes('teal'), expected_kind='image')

    subj_doc_id = uuid4()
    subj_item_id = uuid4()
    subj_doc = SubjectDocument(
        id=subj_doc_id,
        projectId=pid,
        kind='subject',
        data=SubjectData(
            description='Lead character sheet',
            category='character',
            main=AssetRef(
                assetId=ref_img.id,
                kind='image',
                revision=ref_img.revision,
                fingerprint=ref_img.fingerprint,
            ),
        ),
    )
    subj_item = SubjectCanvasItem(
        id=subj_item_id,
        projectId=pid,
        kind='subject',
        title='Lin',
        position=Point(x=0, y=0),
        width=220,
        height=160,
        locked=True,
        binding=EditorBinding(role='editor', objectRef=EditorRef(id=subj_doc_id, kind='subject')),
    )
    assert send(store, pid, 'editor.create', session=session, document=subj_doc).status == 'applied'
    assert send(store, pid, 'canvas.show', session=session, item=subj_item, positionSpace='canvas').status == 'applied'

    locked_snap = store.snapshot(pid)
    persisted_subj = next(it for it in locked_snap.canvasItems if it.id == subj_item_id)

    plan = one_scene(
        'Signal',
        'Scene 1',
        scene_id='1-1',
        overview='Locked subject projection check.',
        style=DramaStyleSpec(stylePreset='none', progressivePlacement=True),
        assets=(
            make_asset(
                'char_01',
                'character',
                'Lin',
                description='Lead investigator',
                existingSubjectItemId=subj_item_id,
            ),
            make_asset('scene_01', 'scene', 'Hall', description='Concrete hall'),
        ),
        shots=(
            make_shot(
                '1-1-01',
                4000,
                'Lin steps into the hall.',
                src.id,
                'L1',
                characterKeys=('char_01',),
                sceneKey='scene_01',
                subjectRefs=(state_ref('@char_01'),),
                environmentRef=state_ref('@scene_01'),
                firstFrame='@scene_01 wide shot of @char_01 standing at the entrance.',
                actionAndLanding='@char_01 walks forward and stops.',
            ),
        ),
    )

    prog_batch, prog_preview = prepare_storyboard(locked_snap, plan, mode='workbench_workflow')
    assert prog_preview['mode'] == 'progressive_workflow'
    assert storyboard_placement_mode(prog_batch.payload) == 'progressive_workflow'
    confirmed_payload, _ = confirmed_storyboard(
        prog_batch.model_dump_json(),
        UUID(prog_preview['version']),
    )
    assert storyboard_placement_mode(confirmed_payload) == 'progressive_workflow'

    pinned_refs = [
        ref
        for op in prog_batch.payload.operations
        if op.type == 'canvas.createGeneration'
        for ref in op.payload.references
        if isinstance(ref, PinnedReference)
    ]
    assert len(pinned_refs) == 1
    assert pinned_refs[0].sourceVersion == CanvasItemVersion(
        objectType='canvas_item',
        id=persisted_subj.id,
        revision=persisted_subj.revision,
    )

    wb_plan = plan.model_copy(update={'style': DramaStyleSpec(stylePreset='none', progressivePlacement=False)})
    wb_batch, wb_preview = prepare_storyboard(locked_snap, wb_plan, mode='workbench_workflow')
    assert wb_preview['mode'] == 'workbench_workflow'
    assert storyboard_placement_mode(wb_batch.payload) == 'workbench_workflow'
    apply_receipt = send(
        store,
        pid,
        'creation.batch',
        session=session,
        operations=[op.model_dump(mode='json') for op in wb_batch.payload.operations],
    )
    assert apply_receipt.status == 'applied', apply_receipt
    after_wb = store.snapshot(pid)
    assert len(after_wb.jobs) == 0

    wb_readback = verify_place_artifact_readback(
        after_wb,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert wb_readback.passed is True

    vid_id = UUID(wb_preview['shots'][0]['videoItemId'])
    missing_video_snap = after_wb.model_copy(
        update={'canvasItems': tuple(it for it in after_wb.canvasItems if it.id != vid_id)}
    )
    missing_vid_report = verify_place_artifact_readback(
        missing_video_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert missing_vid_report.passed is False
    assert any(d.code == 'place_shot_node_missing' for d in missing_vid_report.discrepancies)

    missing_edges_snap = after_wb.model_copy(update={'references': ()})
    missing_edge_report = verify_place_artifact_readback(
        missing_edges_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert missing_edge_report.passed is False
    assert any(d.code == 'place_reference_edge_missing' for d in missing_edge_report.discrepancies)

    vid_item_obj = next(it for it in after_wb.canvasItems if it.id == vid_id)
    vid_spec_id = vid_item_obj.binding.objectRef.id
    tampered_prompt_snap = after_wb.model_copy(
        update={
            'generationSpecs': tuple(
                sp.model_copy(update={'prompt': 'Non-empty but incorrect replacement prompt.'})
                if sp.id == vid_spec_id
                else sp
                for sp in after_wb.generationSpecs
            )
        }
    )
    tampered_prompt_report = verify_place_artifact_readback(
        tampered_prompt_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert tampered_prompt_report.passed is False
    assert any(
        d.code == 'place_shot_node_corrupted' and d.targetId == str(vid_id)
        for d in tampered_prompt_report.discrepancies
    )

    img_id = UUID(wb_preview['shots'][0]['imageItemId'])
    img_item_obj = next(it for it in after_wb.canvasItems if it.id == img_id)
    wrong_bound_snap = after_wb.model_copy(
        update={
            'canvasItems': tuple(
                it.model_copy(update={'binding': img_item_obj.binding})
                if it.id == vid_id
                else it
                for it in after_wb.canvasItems
            )
        }
    )
    wrong_bound_report = verify_place_artifact_readback(
        wrong_bound_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert wrong_bound_report.passed is False
    assert any(
        d.code == 'place_shot_node_corrupted' and d.targetId == str(vid_id)
        for d in wrong_bound_report.discrepancies
    )

    for corrupt_patch in ({'title': 'Tampered Shot Title'}, {'parentId': None}):
        corrupted_meta_snap = after_wb.model_copy(
            update={
                'canvasItems': tuple(
                    it.model_copy(update=corrupt_patch) if it.id == vid_id else it
                    for it in after_wb.canvasItems
                )
            }
        )
        corrupted_meta_report = verify_place_artifact_readback(
            corrupted_meta_snap,
            expected_meta=wb_preview,
            mode='workbench_workflow',
            locale='en-US',
        )
        assert corrupted_meta_report.passed is False
        assert any(
            d.code == 'place_shot_node_corrupted' and d.targetId == str(vid_id)
            for d in corrupted_meta_report.discrepancies
        )

    text_node_id = UUID(wb_preview['shots'][0]['textItemId'])
    diff_res = storyboard_diff(
        after_wb,
        wb_batch.payload,
        StoryboardRevision(changes=(ShotChange(itemId=text_node_id, text='Updated shot text\n\n[1] L1'),)),
        lambda _aid: None,
    )
    assert len(diff_res['changes']) == 1
    assert diff_res['changes'][0]['status'] == 'review'

    from opendirector.domain.providers import higgsfield

    direct_video_model = {
        'id': str(uuid4()),
        'url': higgsfield.BASE,
        'kind': 'video',
        'modelId': higgsfield.MUSE,
        'protocol': 'higgsfield_open',
        'connectionType': 'api',
        'authMode': 'bearer',
    }
    direct_rules = {
        'allowedKinds': ('text', 'image', 'audio'),
        'maxImages': 4,
        'videoModes': ('reference', 'first_frame'),
        'generateAudioOptions': (True, False),
        'audioReferenceStandalone': True,
        'referenceImageResolutions': ('720P', '1080P'),
        'videoCapabilities': {
            'defaultResolution': '720P',
            'outputs': [{'resolution': '720P', 'durations': [5, 10]}],
        },
        'aspectRatios': ('16:9',),
    }
    assert resolve_video_shot_frame_binding(direct_rules) == ('reference', 'reference')
    assert resolve_default_video_resolution(direct_rules, video_mode='reference', has_image_refs=True) == '720P'
    assert _adapt_video_parameters('9:16', 4.0, direct_rules) == ('16:9', 5.0, True, 'model_capability_aligned')

    direct_batch, direct_preview = prepare_storyboard(
        locked_snap,
        plan,
        mode='progressive_workflow',
        video_model_config=direct_video_model,
    )
    assert direct_preview['resolvedCapabilities']['videoModel']['directReferenceVideo'] is True
    assert direct_preview['shots'][0]['imageItemId'] is None
    assert direct_preview['shots'][0]['videoItemId'] is not None
    direct_pinned = [
        ref
        for op in direct_batch.payload.operations
        if op.type == 'canvas.createGeneration'
        for ref in op.payload.references
        if isinstance(ref, PinnedReference)
    ]
    assert direct_pinned and direct_pinned[0].sourceVersion == CanvasItemVersion(
        objectType='canvas_item',
        id=persisted_subj.id,
        revision=persisted_subj.revision,
    )

    oversized_plan = one_scene(
        'Too Long',
        'Scene 1',
        scene_id='1-1',
        overview='Single 18s unsplittable shot.',
        shots=(
            make_shot(
                '1-1-01',
                18000,
                'Continuous 18-second aerial shot.',
                src.id,
                'L1',
                firstFrame='Aerial view over desert ridge.',
                actionAndLanding='Helicopter rises into the clouds.',
            ),
        ),
    )
    l5 = run_l5_gate_checklist(oversized_plan, snapshot=locked_snap, locale='en-US')
    assert l5.passed is False
    assert any(item.code == 'l5_clip_duration_infeasible' and item.severity == 'blocker' for item in l5.items)
