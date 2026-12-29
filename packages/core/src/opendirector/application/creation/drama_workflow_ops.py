"""Canvas workflow operations for Short Drama: progressive shot expansion, model binding, and packed-clip unpacking."""
from __future__ import annotations

from collections import Counter
import math
import re
from typing import Any, Literal
from uuid import UUID, uuid4, uuid5

from opendirector.application.creation.creation_canvas import visible_item_ids
from opendirector.domain.creation.base import ObjectVersion, Point
from opendirector.domain.creation.canvas import (
    AudioCanvasItem,
    EditorBinding,
    EditorRef,
    EmptyBinding,
    GenerationBinding,
    GenerationSpecRef,
    GroupCanvasItem,
    ImageCanvasItem,
    TimelineCanvasItem,
    VideoCanvasItem,
)
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.contract_messages import contract_text
from opendirector.domain.creation.drama_canvas_projector import (
    _adapt_video_parameters,
    resolve_default_video_resolution,
    resolve_video_shot_frame_binding,
    timed,
)
from opendirector.domain.creation.drama_clip_planner import (
    ClipPlan,
    extract_video_capability_profile,
    format_clip_shot_range_label,
    plan_capability_clips,
    scoped_clip_shots,
)
from opendirector.domain.creation.drama_diagnostics import verify_place_artifact_readback
from opendirector.domain.creation.drama_prompt_compiler import (
    compile_clip_prompts,
    compile_shot_prompts,
)
from opendirector.domain.creation.drama_registry import (
    ASPECT_DIMENSIONS,
    DRAMA_CREATION_COPY,
    DramaStyleSpec,
    infer_drama_locale,
    resolve_anchor_aspect_ratio,
)
from opendirector.domain.creation.drama_script import (
    Citation,
    Scene,
    Shot,
    Storyboard,
    compute_compile_clip_duration_ms,
    effective_shot_key,
    extract_shot_dialogue,
    storyboard_clip_bounds_ms,
    storyboard_error,
)
from opendirector.domain.creation.editors import TimelineData, TimelineDocument, TimelineTrack
from opendirector.domain.creation.generation import (
    AudioGenerationSpec,
    AudioParameters,
    FollowingReference,
    FollowingSource,
    ImageGenerationSpec,
    ImageParameters,
    VideoGenerationSpec,
    VideoParameters,
)
from opendirector.domain.input_rules import input_rules
from opendirector.domain.projects import ProjectError


def parse_tag_map(tags: tuple[str, ...]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for tag in tags:
        if ':' in tag:
            prefix, _, val = tag.partition(':')
            parsed[prefix] = val
    return parsed


def parse_order_number(raw: str | None) -> float:
    if not raw:
        return 9999.0
    try:
        val = float(raw)
        return val if math.isfinite(val) else 9999.0
    except ValueError:
        return 9999.0


def _build_plan_shots_lookup(plan: Storyboard | None) -> dict[str, tuple[Scene, Shot, str]]:
    lookup: dict[str, tuple[Scene, Shot, str]] = {}
    if plan is None:
        return lookup
    g_idx = 0
    for sc in plan.scenes:
        for sh in sc.shots:
            g_idx += 1
            ek = effective_shot_key(sh, g_idx)
            lookup[ek] = (sc, sh, ek)
            lookup.setdefault(sh.number, (sc, sh, ek))
            if sh.shotKey:
                lookup[sh.shotKey] = (sc, sh, ek)
    return lookup


def expand_workflow_shots(
    service,
    project_id: UUID,
    *,
    workflow_id: str | None = None,
    shot_keys: tuple[str, ...] = (),
    segment_id: str | None = None,
    storyboard: Storyboard | None = None,
    prepare_output_nodes: bool = False,
    session: str | None = None,
    source: str = 'ui',
    operation_id: UUID | None = None,
    locale: str | None = None,
) -> dict:
    """Dynamically grow downstream `shot-video` / `shot-audio` and output nodes with zero swimlane overlap."""
    snapshot = service.projects.snapshot(project_id)
    visible_ids = visible_item_ids(snapshot)
    workflows_found: list[str] = []
    for item in snapshot.canvasItems:
        if item.id not in visible_ids:
            continue
        wf = parse_tag_map(item.tags).get('drama')
        if wf and wf not in workflows_found:
            workflows_found.append(wf)
    target_wf = workflow_id or (workflows_found[-1] if workflows_found else None)
    if not target_wf or target_wf not in workflows_found:
        raise storyboard_error('storyboard_timeline_missing', locale)

    plan = storyboard or service._load_workflow_plan(project_id, target_wf)
    style = plan.style if (plan and plan.style) else DramaStyleSpec(stylePreset='none')
    img_cfg, vid_cfg, aud_cfg = (
        service._resolve_style_models(plan, snapshot=snapshot) if plan is not None else (None, None, None)
    )
    if img_cfg is None:
        img_cfg = service._resolve_default_model_config('image', snapshot=snapshot)
    if vid_cfg is None:
        vid_cfg = service._resolve_default_model_config('video', snapshot=snapshot)
    eff_image_model_id: UUID | None = style.imageModelConfigId
    if eff_image_model_id is None and img_cfg is not None and img_cfg.get('id'):
        try:
            eff_image_model_id = UUID(str(img_cfg['id']))
        except ValueError:
            eff_image_model_id = None
    eff_video_model_id: UUID | None = style.videoModelConfigId
    if eff_video_model_id is None and vid_cfg is not None and vid_cfg.get('id'):
        try:
            eff_video_model_id = UUID(str(vid_cfg['id']))
        except ValueError:
            eff_video_model_id = None
    image_rules = input_rules(img_cfg) if img_cfg is not None and img_cfg.get('kind') == 'image' else None
    video_rules = input_rules(vid_cfg) if vid_cfg is not None and vid_cfg.get('kind') == 'video' else None
    speech_rules = input_rules(aud_cfg) if aud_cfg is not None and aud_cfg.get('kind') == 'audio' else None
    specs_by_id = {sp.id: sp for sp in snapshot.generationSpecs}
    assets_by_id = {a.id: a for a in snapshot.assets}
    active_refs_by_spec: dict[UUID, list] = {}
    for ref_entry in snapshot.references:
        if ref_entry.active:
            active_refs_by_spec.setdefault(ref_entry.targetSpecId, []).append(ref_entry)

    plan_shots_by_key = _build_plan_shots_lookup(plan)

    subject_item_by_key: dict[str, UUID] = {}
    anchor_item_by_key: dict[str, UUID] = {}
    shot_nodes: dict[str, dict[str, Any]] = {}
    wf_scene_groups: list[GroupCanvasItem] = []
    wf_root_items: list[Any] = []
    anchor_gen_ids: list[str] = []
    existing_rough_cut_item: TimelineCanvasItem | None = None
    existing_fc_placeholder_item: VideoCanvasItem | None = None
    discovered_locale: str | None = None
    discovered_aspect = style.aspectRatio
    discovered_title: str | None = plan.title if plan else None
    workflow_is_progressive = False

    for item in snapshot.canvasItems:
        if item.id not in visible_ids:
            continue
        tmap = parse_tag_map(item.tags)
        if tmap.get('drama') != target_wf:
            continue
        if item.parentId is None:
            wf_root_items.append(item)
        if tmap.get('drama-locale') in DRAMA_CREATION_COPY:
            discovered_locale = tmap['drama-locale']
        if tmap.get('drama-aspect') in ASPECT_DIMENSIONS:
            discovered_aspect = tmap['drama-aspect']  # type: ignore[assignment]
        if not discovered_title and tmap.get('drama-title'):
            discovered_title = tmap['drama-title']
        if tmap.get('drama-progressive') == '1' or tmap.get('drama-mode') == 'progressive_workflow':
            workflow_is_progressive = True
        role = tmap.get('drama-role')
        if role == 'overview' and not discovered_title:
            discovered_title = re.sub(r'\s*·\s*\d+(?:\.\d+)?\s*s$', '', item.title).strip() or item.title
        elif role == 'rough-cut' and isinstance(item, TimelineCanvasItem):
            existing_rough_cut_item = item
        elif role == 'final-cut-placeholder' and isinstance(item, VideoCanvasItem):
            existing_fc_placeholder_item = item
        elif role == 'scene-group' and isinstance(item, GroupCanvasItem):
            wf_scene_groups.append(item)
        elif role == 'subject' and tmap.get('drama-asset'):
            subject_item_by_key[tmap['drama-asset']] = item.id
        elif role in {'character-anchor', 'scene', 'prop'}:
            if tmap.get('drama-asset'):
                anchor_item_by_key[tmap['drama-asset']] = item.id
            if getattr(item.binding, 'role', None) == 'generation' and not getattr(item, 'locked', False):
                anchor_gen_ids.append(str(item.id))
        elif role in {'shot-image', 'shot-video', 'shot-audio'} and tmap.get('drama-shot'):
            sk = tmap['drama-shot']
            rec = shot_nodes.setdefault(sk, {'tags': tmap, 'image': None, 'video': None, 'audio': None})
            if role == 'shot-image':
                rec['image'] = item
                rec['tags'] = tmap
            elif role == 'shot-video':
                rec['video'] = item
                if rec['image'] is None:
                    rec['tags'] = tmap
            elif role == 'shot-audio':
                rec['audio'] = item

    existing_rendered_fc_item: VideoCanvasItem | None = None
    if existing_rough_cut_item is not None:
        tl_editor_id = existing_rough_cut_item.binding.objectRef.id
        for item in reversed(snapshot.canvasItems):
            if item.id not in visible_ids or not isinstance(item, VideoCanvasItem):
                continue
            if getattr(item.binding, 'role', None) != 'material':
                continue
            mat_asset = assets_by_id.get(item.binding.objectRef.assetId)
            if (
                mat_asset is not None
                and mat_asset.provenance.source == 'rendered'
                and mat_asset.provenance.editorDocumentId == tl_editor_id
            ):
                existing_rendered_fc_item = item
                break

    requested_keys = set(shot_keys)
    content_loc = discovered_locale or (
        infer_drama_locale(plan.title, plan.overview, fallback=locale) if plan else 'zh-CN'
    )
    copy = DRAMA_CREATION_COPY['en-US' if content_loc == 'en-US' else 'zh-CN']
    cmd_id = operation_id or uuid4()
    operations: list[dict] = []
    expected_versions: dict[tuple[str, UUID], ObjectVersion] = {}
    created_vid_ids: list[str] = []
    created_aud_ids: list[str] = []
    target_run_ids: list[str] = []
    seq = 0

    def next_uid(lbl: str) -> UUID:
        nonlocal seq
        seq += 1
        return uuid5(cmd_id, f'{seq}:{lbl}')

    if prepare_output_nodes and eff_image_model_id is not None:
        seen_img_specs: set[UUID] = set()
        for item in snapshot.canvasItems:
            if item.id not in visible_ids or getattr(item, 'locked', False):
                continue
            tmap = parse_tag_map(item.tags)
            if tmap.get('drama') != target_wf or getattr(item.binding, 'role', None) != 'generation':
                continue
            sp = specs_by_id.get(item.binding.objectRef.id)
            if sp is None or sp.kind != 'image' or sp.id in seen_img_specs:
                continue
            seen_img_specs.add(sp.id)
            if sp.modelConfigId is not None and service._resolve_model_config(sp.modelConfigId, 'image') is not None:
                continue
            eff_ratio = resolve_anchor_aspect_ratio(
                sp.parameters.aspectRatio or discovered_aspect,
                image_rules,
            )
            up_sp = sp.model_copy(
                update={
                    'modelConfigId': eff_image_model_id,
                    'parameters': sp.parameters.model_copy(update={'aspectRatio': eff_ratio, 'size': 'auto'}),
                }
            )
            operations.append(dict(type='generationSpec.update', payload=dict(spec=up_sp.model_dump(mode='json'))))
            expected_versions[('generation_spec', sp.id)] = ObjectVersion(
                objectType='generation_spec', id=sp.id, revision=sp.revision
            )

    def _shot_sort_key(kv: tuple[str, dict[str, Any]]) -> tuple[float, str]:
        return (parse_order_number(kv[1]['tags'].get('drama-order')), kv[0])

    sorted_shot_entries = sorted(shot_nodes.items(), key=_shot_sort_key)

    target_shot_coords: dict[str, tuple[float, float, float, float]] = {}
    group_target_heights: dict[UUID, float] = {}
    groups_by_id = {g.id: g for g in wf_scene_groups}

    if workflow_is_progressive and wf_scene_groups:
        shots_by_group: dict[UUID, list[tuple[str, dict[str, Any]]]] = {}
        for sk, info in sorted_shot_entries:
            img_it = info.get('image')
            if img_it is not None and img_it.parentId in groups_by_id:
                shots_by_group.setdefault(img_it.parentId, []).append((sk, info))

        for gid, g_shots in shots_by_group.items():
            if not g_shots:
                continue
            will_have_video = False
            has_any_audio = False
            for sk, info in g_shots:
                tmap_s = info['tags']
                plan_p = plan_shots_by_key.get(sk)
                sh_o = plan_p[1] if plan_p else None
                sh_num = sh_o.number if sh_o else (info['image'].title.split('·')[0].strip() if info.get('image') else sk)
                in_scope = (
                    (not requested_keys or sk in requested_keys or sh_num in requested_keys)
                    and (
                        not segment_id
                        or tmap_s.get('drama-segment') == segment_id
                        or (sh_o is not None and sh_o.segmentId == segment_id)
                    )
                )
                if info.get('video') is not None or in_scope:
                    will_have_video = True
                dlg_s = extract_shot_dialogue(sh_o) if sh_o is not None else ''
                if info.get('audio') is not None or (in_scope and dlg_s and style.speechModelConfigId is not None):
                    has_any_audio = True
            if not will_have_video:
                continue
            sample_img = g_shots[0][1]['image']
            c_w = float(sample_img.width or 180.0)
            c_h = float(sample_img.height or 124.0)
            c_gap = 12.0
            pad = 16.0
            hdr_h = 34.0
            pair_step_y = max(235.0, round(c_h + 111.0, 1))
            aud_step_y = round(c_h + 56.0, 1)
            grid_row_gap = 56.0
            cols_per_row = min(5, max(1, len(g_shots)))
            num_rows = math.ceil(len(g_shots) / cols_per_row)
            pair_h = pair_step_y + c_h + (aud_step_y if has_any_audio else 0.0)
            row_stride = pair_h + grid_row_gap
            group_target_heights[gid] = round(
                hdr_h + num_rows * pair_h + max(0, num_rows - 1) * grid_row_gap + pad,
                1,
            )
            for idx_in_g, (sk, _) in enumerate(g_shots):
                g_col = idx_in_g % cols_per_row
                g_row = idx_in_g // cols_per_row
                tx = round(pad + g_col * (c_w + c_gap), 1)
                t_img_y = round(hdr_h + g_row * row_stride, 1)
                t_vid_y = round(t_img_y + pair_step_y, 1)
                t_aud_y = round(t_vid_y + aud_step_y, 1)
                target_shot_coords[sk] = (tx, t_img_y, t_vid_y, t_aud_y)

    parent_moves: list[dict] = []
    shot_image_ids_in_order: list[str] = []
    all_shot_video_ids: list[str] = []
    all_shot_audio_ids: list[str] = []

    for sk, info in sorted_shot_entries:
        img_item = info.get('image')
        if img_item is None:
            direct_vid_item = info.get('video')
            if direct_vid_item is not None:
                if not getattr(direct_vid_item, 'locked', False):
                    all_shot_video_ids.append(str(direct_vid_item.id))
                    target_run_ids.append(str(direct_vid_item.id))
                if getattr(direct_vid_item.binding, 'role', None) == 'generation':
                    existing_v_spec = specs_by_id.get(direct_vid_item.binding.objectRef.id)
                    if existing_v_spec is not None and existing_v_spec.kind == 'video':
                        node_v_model_id = (
                            existing_v_spec.modelConfigId
                            if (
                                existing_v_spec.modelConfigId is not None
                                and service._resolve_model_config(existing_v_spec.modelConfigId, 'video') is not None
                            )
                            else eff_video_model_id
                        )
                        if node_v_model_id != existing_v_spec.modelConfigId:
                            up_v_spec = existing_v_spec.model_copy(update={'modelConfigId': node_v_model_id})
                            operations.append(
                                dict(type='generationSpec.update', payload=dict(spec=up_v_spec.model_dump(mode='json')))
                            )
                            expected_versions[('generation_spec', existing_v_spec.id)] = ObjectVersion(
                                objectType='generation_spec',
                                id=existing_v_spec.id,
                                revision=existing_v_spec.revision,
                            )
            if info.get('audio') is not None and not getattr(info['audio'], 'locked', False):
                all_shot_audio_ids.append(str(info['audio'].id))
                target_run_ids.append(str(info['audio'].id))
            continue

        if not getattr(img_item, 'locked', False):
            shot_image_ids_in_order.append(str(img_item.id))
        coords = target_shot_coords.get(sk)
        if coords is not None and not getattr(img_item, 'locked', False):
            tx, t_img_y, _, _ = coords
            if abs(img_item.position.x - tx) > 0.5 or abs(img_item.position.y - t_img_y) > 0.5:
                parent_moves.append(
                    dict(
                        itemId=str(img_item.id),
                        position=Point(x=tx, y=t_img_y).model_dump(mode='json'),
                        positionSpace='parent' if img_item.parentId else 'canvas',
                    )
                )
                expected_versions[('canvas_item', img_item.id)] = ObjectVersion(
                    objectType='canvas_item', id=img_item.id, revision=img_item.revision
                )

        tmap = info['tags']
        plan_pair = plan_shots_by_key.get(sk)
        sc_obj = plan_pair[0] if plan_pair else None
        sh_obj = plan_pair[1] if plan_pair else None
        shot_num = sh_obj.number if sh_obj else img_item.title.split('·')[0].strip()
        in_filter = (
            (not requested_keys or sk in requested_keys or shot_num in requested_keys)
            and (
                not segment_id
                or tmap.get('drama-segment') == segment_id
                or (sh_obj is not None and sh_obj.segmentId == segment_id)
            )
        )
        if not in_filter:
            if info.get('video') is not None:
                all_shot_video_ids.append(str(info['video'].id))
                if coords is not None and not getattr(info['video'], 'locked', False):
                    tx, _, t_vid_y, _ = coords
                    if abs(info['video'].position.x - tx) > 0.5 or abs(info['video'].position.y - t_vid_y) > 0.5:
                        parent_moves.append(
                            dict(
                                itemId=str(info['video'].id),
                                position=Point(x=tx, y=t_vid_y).model_dump(mode='json'),
                                positionSpace='parent' if info['video'].parentId else 'canvas',
                            )
                        )
                        expected_versions[('canvas_item', info['video'].id)] = ObjectVersion(
                            objectType='canvas_item', id=info['video'].id, revision=info['video'].revision
                        )
            if info.get('audio') is not None:
                all_shot_audio_ids.append(str(info['audio'].id))
            continue

        numbers = tuple(n for n in tmap.get('drama-subshot-nums', '').split(',') if n) or (shot_num,)
        label = format_clip_shot_range_label(numbers)
        raw_ms = tmap.get('drama-duration-ms', '')
        dur_ms = int(raw_ms) if raw_ms.isdecimal() else (sh_obj.durationMs if sh_obj else 4000)
        clip_ms = (
            int(tmap['drama-clip-duration-ms'])
            if tmap.get('drama-clip-duration-ms', '').isdigit()
            else compute_compile_clip_duration_ms(dur_ms)
        )
        common_tags = tuple(
            tg for tg in img_item.tags
            if tg.startswith(
                (
                    'drama:',
                    'drama-aspect:',
                    'drama-order:',
                    'drama-shot:',
                    'drama-subshots:',
                    'drama-subshot-nums:',
                    'drama-subshot-durs:',
                    'drama-packed:',
                    'drama-duration-ms:',
                    'drama-clip-duration-ms:',
                    'drama-segment:',
                    'drama-pinned-rev:',
                )
            )
        )
        vid_pos = (
            Point(x=coords[0], y=coords[2])
            if coords is not None
            else Point(x=img_item.position.x, y=img_item.position.y + img_item.height + 20.0)
        )
        aud_pos = (
            Point(x=coords[0], y=coords[3])
            if coords is not None
            else Point(x=img_item.position.x, y=img_item.position.y + (img_item.height + 20.0) * 2)
        )

        if info.get('video') is not None:
            existing_vid_item = info['video']
            target_run_ids.append(str(existing_vid_item.id))
            all_shot_video_ids.append(str(existing_vid_item.id))
            if coords is not None and not getattr(existing_vid_item, 'locked', False):
                if (
                    abs(existing_vid_item.position.x - vid_pos.x) > 0.5
                    or abs(existing_vid_item.position.y - vid_pos.y) > 0.5
                ):
                    parent_moves.append(
                        dict(
                            itemId=str(existing_vid_item.id),
                            position=vid_pos.model_dump(mode='json'),
                            positionSpace='parent' if existing_vid_item.parentId else 'canvas',
                        )
                    )
                    expected_versions[('canvas_item', existing_vid_item.id)] = ObjectVersion(
                        objectType='canvas_item',
                        id=existing_vid_item.id,
                        revision=existing_vid_item.revision,
                    )
            if getattr(existing_vid_item.binding, 'role', None) == 'generation':
                existing_spec = specs_by_id.get(existing_vid_item.binding.objectRef.id)
                if existing_spec is not None and existing_spec.kind == 'video':
                    node_vid_cfg = (
                        service._resolve_model_config(existing_spec.modelConfigId, 'video')
                        if existing_spec.modelConfigId is not None
                        else vid_cfg
                    )
                    node_vid_rules = (
                        input_rules(node_vid_cfg)
                        if node_vid_cfg is not None and node_vid_cfg.get('kind') == 'video'
                        else None
                    )
                    req_mode, req_ref_role = resolve_video_shot_frame_binding(node_vid_rules)
                    if req_ref_role == 'reference':
                        for ex_ref in active_refs_by_spec.get(existing_spec.id, ()):
                            if ex_ref.role in {'first_frame', 'last_frame'}:
                                updated_ref = ex_ref.model_copy(update={'role': 'reference'})
                                operations.append(
                                    dict(
                                        type='reference.update',
                                        payload=dict(reference=updated_ref.model_dump(mode='json')),
                                    )
                                )
                                expected_versions[('reference', ex_ref.id)] = ObjectVersion(
                                    objectType='reference',
                                    id=ex_ref.id,
                                    revision=ex_ref.revision,
                                )
                    node_model_id = existing_spec.modelConfigId or eff_video_model_id
                    next_params_updates: dict = {}
                    if req_mode == 'reference' and existing_spec.parameters.videoMode == 'first_frame':
                        next_params_updates['videoMode'] = 'reference'
                    if node_vid_rules is not None and (
                        req_mode == 'reference' or existing_spec.modelConfigId is None
                    ):
                        cur_ratio = existing_spec.parameters.aspectRatio or discovered_aspect
                        cur_dur = float(
                            existing_spec.parameters.durationSeconds
                            or max(1, min(60, math.ceil(clip_ms / 1000.0)))
                        )
                        ad_ratio, ad_dur, ad_audio, _ = _adapt_video_parameters(
                            cur_ratio,
                            cur_dur,
                            node_vid_rules,
                        )
                        ad_res = resolve_default_video_resolution(
                            node_vid_rules,
                            video_mode=req_mode,
                        )
                        allowed_res = (
                            node_vid_rules.get('referenceImageResolutions')
                            if (req_mode == 'reference' and node_vid_rules.get('referenceImageResolutions') is not None)
                            else node_vid_rules.get('outputResolutions')
                        ) or ()
                        if ad_ratio != existing_spec.parameters.aspectRatio:
                            next_params_updates['aspectRatio'] = ad_ratio
                        if ad_dur != existing_spec.parameters.durationSeconds:
                            next_params_updates['durationSeconds'] = ad_dur
                        if ad_audio != existing_spec.parameters.generateAudio:
                            next_params_updates['generateAudio'] = ad_audio
                        if existing_spec.parameters.resolution != 'auto' and (
                            not allowed_res or existing_spec.parameters.resolution not in allowed_res
                        ):
                            next_params_updates['resolution'] = ad_res
                        elif existing_spec.parameters.resolution == 'auto' and ad_res != 'auto':
                            next_params_updates['resolution'] = ad_res
                    if node_model_id != existing_spec.modelConfigId or next_params_updates:
                        updated_params = (
                            existing_spec.parameters.model_copy(update=next_params_updates)
                            if next_params_updates
                            else existing_spec.parameters
                        )
                        updated_spec = existing_spec.model_copy(
                            update={
                                'modelConfigId': node_model_id,
                                'parameters': updated_params,
                            }
                        )
                        operations.append(
                            dict(
                                type='generationSpec.update',
                                payload=dict(spec=updated_spec.model_dump(mode='json')),
                            )
                        )
                        expected_versions[('generation_spec', existing_spec.id)] = ObjectVersion(
                            objectType='generation_spec',
                            id=existing_spec.id,
                            revision=existing_spec.revision,
                        )
        else:
            sub_keys = [k.strip() for k in tmap.get('drama-subshots', '').split(',') if k.strip()]
            sub_shots = [plan_shots_by_key[k][1] for k in sub_keys if k in plan_shots_by_key]
            compiled_p = None
            if plan is not None and len(sub_shots) >= 2:
                sum_ms = max(1000, sum(s.durationMs for s in sub_shots))
                tmp_clip = ClipPlan(
                    clipIndex=1,
                    clipKey=sk,
                    clipLabel=label,
                    sceneIndex=1,
                    sceneId=(sc_obj.sceneId if (sc_obj and sc_obj.sceneId) else '1-1'),
                    sceneTitle=sc_obj.title if sc_obj else '',
                    shots=scoped_clip_shots(
                        tuple(sub_shots),
                        Counter(sh.beatGroupId for sh in sc_obj.shots if sh.beatGroupId) if sc_obj else Counter(),
                    ),
                    subShotKeys=tuple(sub_keys[:len(sub_shots)]),
                    subShotNumbers=tuple(s.number for s in sub_shots),
                    durationMs=sum_ms,
                    compileClipDurationMs=max(1000, clip_ms),
                    attachedReferenceKeys=tuple(anchor_item_by_key.keys()),
                    isPackedMultiShot=True,
                )
                compiled_p = compile_clip_prompts(plan, tmp_clip, locale=content_loc)
            elif plan is not None and sh_obj is not None:
                compiled_p = compile_shot_prompts(
                    plan,
                    sh_obj,
                    scene_id=sc_obj.sceneId if sc_obj else None,
                    scene_title=sc_obj.title if sc_obj else '',
                    locale=content_loc,
                    attached_reference_keys=set(anchor_item_by_key.keys()),
                )
            vid_prompt = compiled_p.videoPrompt if compiled_p else f'{shot_num} motion shot'
            raw_vid_dur_s = float(max(1, min(60, math.ceil(clip_ms / 1000.0))))
            vid_eff_ratio, vid_dur_s, vid_gen_audio, _ = _adapt_video_parameters(
                discovered_aspect,
                raw_vid_dur_s,
                video_rules,
            )
            vid_mode, vid_ref_role = resolve_video_shot_frame_binding(video_rules)
            vid_eff_res = resolve_default_video_resolution(video_rules, video_mode=vid_mode)

            vid_spec_id = next_uid(f'exp-vid-spec:{sk}')
            vid_item_id = next_uid(f'exp-vid-item:{sk}')
            vid_ref = FollowingReference(
                id=next_uid(f'exp-vid-ref:{sk}'),
                projectId=project_id,
                targetSpecId=vid_spec_id,
                binding='follow_current',
                role=vid_ref_role,
                order=0,
                source=FollowingSource(id=img_item.id),
            )
            vid_spec = VideoGenerationSpec(
                id=vid_spec_id,
                projectId=project_id,
                kind='video',
                purpose='generation',
                modelConfigId=eff_video_model_id,
                prompt=vid_prompt[:20000],
                parameters=VideoParameters(
                    videoMode=vid_mode,
                    aspectRatio=vid_eff_ratio,
                    resolution=vid_eff_res,
                    durationSeconds=vid_dur_s,
                    generateAudio=vid_gen_audio,
                ),
            )
            vid_item = VideoCanvasItem(
                id=vid_item_id,
                projectId=project_id,
                kind='video',
                title=timed(
                    copy['video_packed_title' if len(numbers) > 1 else 'video_title'].format(
                        number=label, count=len(numbers),
                    ),
                    dur_ms,
                ),
                parentId=img_item.parentId,
                position=vid_pos,
                width=img_item.width,
                height=img_item.height,
                tags=(*common_tags, 'drama-role:shot-video'),
                binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=vid_spec_id)),
            )
            operations.append(
                dict(
                    type='canvas.createGeneration',
                    payload=dict(
                        spec=vid_spec.model_dump(mode='json'),
                        item=vid_item.model_dump(mode='json'),
                        references=[vid_ref.model_dump(mode='json')],
                        positionSpace='parent' if img_item.parentId else 'canvas',
                    ),
                )
            )
            created_vid_ids.append(str(vid_item_id))
            target_run_ids.append(str(vid_item_id))
            all_shot_video_ids.append(str(vid_item_id))

        dlg_txt = extract_shot_dialogue(sh_obj) if sh_obj is not None else ''
        if info.get('audio') is not None:
            target_run_ids.append(str(info['audio'].id))
            all_shot_audio_ids.append(str(info['audio'].id))
            if coords is not None and not getattr(info['audio'], 'locked', False):
                if abs(info['audio'].position.x - aud_pos.x) > 0.5 or abs(info['audio'].position.y - aud_pos.y) > 0.5:
                    parent_moves.append(
                        dict(
                            itemId=str(info['audio'].id),
                            position=aud_pos.model_dump(mode='json'),
                            positionSpace='parent' if info['audio'].parentId else 'canvas',
                        )
                    )
                    expected_versions[('canvas_item', info['audio'].id)] = ObjectVersion(
                        objectType='canvas_item', id=info['audio'].id, revision=info['audio'].revision
                    )
        elif dlg_txt and style.speechModelConfigId is not None:
            aud_spec_id = next_uid(f'exp-aud-spec:{sk}')
            aud_item_id = next_uid(f'exp-aud-item:{sk}')
            sp_key = (sh_obj.speakerKey if sh_obj else None) or tmap.get('drama-speaker')
            sp_subj_id = subject_item_by_key.get(sp_key) if sp_key else None
            plan_char_asset = (
                next((a for a in plan.assets if a.key == sp_key and a.kind == 'character'), None)
                if (plan is not None and sp_key)
                else None
            )
            override_vsel = plan_char_asset.defaultVoiceSelection if (sp_subj_id is None and plan_char_asset) else None
            override_vname = (
                (override_vsel.voiceId if override_vsel else plan_char_asset.defaultVoiceName)
                if (sp_subj_id is None and plan_char_asset and (override_vsel or plan_char_asset.defaultVoiceName))
                else (
                    speech_rules.get('defaultVoice')
                    if (speech_rules and speech_rules.get('voiceRequired') and sp_subj_id is None)
                    else None
                )
            )
            aud_mode: Literal['tts', 'unified'] = (
                'unified' if (speech_rules and speech_rules.get('profile') == 'seed-audio') else 'tts'
            )
            aud_spec = AudioGenerationSpec(
                id=aud_spec_id,
                projectId=project_id,
                kind='audio',
                purpose='generation',
                modelConfigId=style.speechModelConfigId,
                prompt=dlg_txt,
                parameters=AudioParameters(
                    creationType='audio',
                    mode=aud_mode,
                    speechSubjectId=sp_subj_id,
                    voice=override_vname,
                    voiceSelection=override_vsel,
                ),
            )
            aud_item = AudioCanvasItem(
                id=aud_item_id,
                projectId=project_id,
                kind='audio',
                title=copy['audio_title'].format(number=shot_num),
                parentId=img_item.parentId,
                position=aud_pos,
                width=img_item.width,
                height=112.0,
                tags=(*common_tags, 'drama-role:shot-audio'),
                binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=aud_spec_id)),
            )
            operations.append(
                dict(
                    type='canvas.createGeneration',
                    payload=dict(
                        spec=aud_spec.model_dump(mode='json'),
                        item=aud_item.model_dump(mode='json'),
                        references=[],
                        positionSpace='parent' if img_item.parentId else 'canvas',
                    ),
                )
            )
            created_aud_ids.append(str(aud_item_id))
            target_run_ids.append(str(aud_item_id))
            all_shot_audio_ids.append(str(aud_item_id))

    ordered_groups = sorted(wf_scene_groups, key=lambda g: (g.position.y, g.position.x))
    effective_group_heights: dict[UUID, float] = {}
    for grp in ordered_groups:
        tgt_h = group_target_heights.get(grp.id, float(grp.height))
        effective_group_heights[grp.id] = max(float(grp.height), tgt_h)
        if tgt_h > float(grp.height) + 0.5 and not getattr(grp, 'locked', False):
            operations.append(
                dict(
                    type='canvas.update',
                    payload=dict(itemId=str(grp.id), height=tgt_h),
                )
            )
            expected_versions[('canvas_item', grp.id)] = ObjectVersion(
                objectType='canvas_item', id=grp.id, revision=grp.revision
            )

    swim_gap = 34.0 if workflow_is_progressive else 80.0
    final_group_rects: list[tuple[float, float, float, float]] = []
    root_moves_by_id: dict[UUID, Point] = {}
    if ordered_groups:
        running_y = float(ordered_groups[0].position.y)
        for grp in ordered_groups:
            eff_h = effective_group_heights[grp.id]
            gx = float(grp.position.x)
            gy = round(max(float(grp.position.y), running_y), 1)
            if not getattr(grp, 'locked', False) and abs(gy - float(grp.position.y)) > 0.5:
                root_moves_by_id[grp.id] = Point(x=gx, y=gy)
                expected_versions[('canvas_item', grp.id)] = ObjectVersion(
                    objectType='canvas_item', id=grp.id, revision=grp.revision
                )
            final_group_rects.append((gx, gy, float(grp.width), eff_h))
            running_y = gy + eff_h + swim_gap

    all_moves = [
        *parent_moves,
        *[
            dict(
                itemId=str(mid),
                position=pt.model_dump(mode='json'),
                positionSpace='canvas',
            )
            for mid, pt in root_moves_by_id.items()
        ],
    ]
    if all_moves:
        operations.append(dict(type='canvas.move', payload=dict(items=all_moves)))

    timeline_item_id_out: str | None = (
        str(existing_rough_cut_item.id) if existing_rough_cut_item is not None else None
    )
    final_cut_item_id_out: str | None = (
        str(existing_rendered_fc_item.id)
        if existing_rendered_fc_item is not None
        else (str(existing_fc_placeholder_item.id) if existing_fc_placeholder_item is not None else None)
    )

    if prepare_output_nodes:
        if final_group_rects:
            min_top_y = min(r[1] for r in final_group_rects)
            max_bot_y = max(r[1] + r[3] for r in final_group_rects)
            max_right_x = max(r[0] + r[2] for r in final_group_rects)
        else:
            min_top_y = min((float(it.position.y) for it in wf_root_items), default=0.0)
            max_bot_y = max((float(it.position.y) + float(it.height) for it in wf_root_items), default=300.0)
            max_right_x = max((float(it.position.x) + float(it.width) for it in wf_root_items), default=600.0)
        mid_y = (min_top_y + max_bot_y) / 2.0
        clean_title = (discovered_title or (plan.title if plan else '') or copy['default_drama_title']).strip()[:80]

        output_x = round(max_right_x + 72.0, 1)
        tl_w, tl_h = 236.0, 148.0
        tl_pos = Point(x=output_x, y=round(mid_y - tl_h / 2.0, 1))
        if existing_rough_cut_item is None:
            tl_doc_id = next_uid('autopilot-rough-cut-doc')
            tl_item_id = next_uid('autopilot-rough-cut-item')
            w_px, h_px = ASPECT_DIMENSIONS[discovered_aspect]
            empty_tl_doc = TimelineDocument(
                id=tl_doc_id,
                projectId=project_id,
                kind='timeline',
                data=TimelineData(
                    fps=24,
                    width=w_px,
                    height=h_px,
                    tracks=(
                        TimelineTrack(
                            id='track-visual',
                            kind='visual',
                            title=copy['visual_track_title'],
                            clips=(),
                        ),
                        TimelineTrack(
                            id='track-dialogue',
                            kind='audio',
                            title=copy['dialogue_track_title'],
                            clips=(),
                        ),
                    ),
                ),
            )
            empty_tl_item = TimelineCanvasItem(
                id=tl_item_id,
                projectId=project_id,
                kind='timeline',
                title=copy['rough_cut_title'][:255],
                position=tl_pos,
                width=tl_w,
                height=tl_h,
                tags=(
                    f'drama:{target_wf}',
                    f'drama-aspect:{discovered_aspect}',
                    f'drama-locale:{content_loc}',
                    'drama-role:rough-cut',
                ),
                binding=EditorBinding(role='editor', objectRef=EditorRef(id=tl_doc_id, kind='timeline')),
            )
            operations.append(dict(type='editor.create', payload=dict(document=empty_tl_doc.model_dump(mode='json'))))
            operations.append(
                dict(type='canvas.show', payload=dict(item=empty_tl_item.model_dump(mode='json'), positionSpace='canvas'))
            )
            timeline_item_id_out = str(tl_item_id)
            eff_tl_right = output_x + tl_w
        else:
            eff_tl_right = float(existing_rough_cut_item.position.x) + float(existing_rough_cut_item.width)

        if existing_rendered_fc_item is None and existing_fc_placeholder_item is None:
            hero_w, hero_h = (
                (248.0, 344.0) if discovered_aspect in {'9:16', '3:4'} else (268.0, 180.0)
            )
            hero_pos = Point(x=round(eff_tl_right + 52.0, 1), y=round(mid_y - hero_h / 2.0, 1))
            fc_suffix = 'Final Cut' if content_loc == 'en-US' else '成片'
            fc_item_id = next_uid('autopilot-final-cut-placeholder')
            fc_placeholder = VideoCanvasItem(
                id=fc_item_id,
                projectId=project_id,
                kind='video',
                title=f'{clean_title} · {fc_suffix}'[:255],
                position=hero_pos,
                width=hero_w,
                height=hero_h,
                tags=(
                    f'drama:{target_wf}',
                    f'drama-aspect:{discovered_aspect}',
                    f'drama-locale:{content_loc}',
                    'drama-role:final-cut-placeholder',
                ),
                binding=EmptyBinding(role='empty'),
            )
            operations.append(
                dict(type='canvas.show', payload=dict(item=fc_placeholder.model_dump(mode='json'), positionSpace='canvas'))
            )
            final_cut_item_id_out = str(fc_item_id)

    all_generation_ids = list(
        dict.fromkeys([*anchor_gen_ids, *shot_image_ids_in_order, *all_shot_video_ids, *all_shot_audio_ids])
    )

    if not operations:
        return dict(
            status='noop',
            projectId=str(project_id),
            workflowId=target_wf,
            eventCursor=snapshot.eventCursor,
            createdVideoCount=0,
            createdAudioCount=0,
            createdVideoItemIds=[],
            createdAudioItemIds=[],
            targetItemIds=target_run_ids,
            allGenerationItemIds=all_generation_ids,
            timelineItemId=timeline_item_id_out,
            finalCutItemId=final_cut_item_id_out,
        )

    batch_cmd = parse_command(
        dict(
            commandId=cmd_id,
            projectId=project_id,
            type='creation.batch',
            expectedVersions=[v.model_dump(mode='json') for v in expected_versions.values()],
            payload=dict(operations=operations),
        )
    )
    receipt = service.canvas.execute(batch_cmd, session=session, source=source)
    if receipt.status == 'rejected':
        issue = receipt.issues[0]
        raise ProjectError(issue.message, 409, code=issue.code)
    return dict(
        status=receipt.status,
        projectId=str(project_id),
        workflowId=target_wf,
        eventCursor=receipt.eventCursor,
        createdVideoCount=len(created_vid_ids),
        createdAudioCount=len(created_aud_ids),
        createdVideoItemIds=created_vid_ids,
        createdAudioItemIds=created_aud_ids,
        targetItemIds=target_run_ids,
        allGenerationItemIds=all_generation_ids,
        timelineItemId=timeline_item_id_out,
        finalCutItemId=final_cut_item_id_out,
        receipt=receipt.model_dump(mode='json'),
    )


def bind_workflow_models(
    service,
    project_id: UUID,
    *,
    workflow_id: str | None = None,
    item_ids: tuple[UUID, ...] = (),
    image_model_config_id: UUID | None = None,
    video_model_config_id: UUID | None = None,
    session: str | None = None,
    source: str = 'ui',
    operation_id: UUID | None = None,
    locale: str | None = None,
) -> dict:
    """Bind missing/unavailable `modelConfigId` and capability-adapted parameters across target workflow nodes."""
    snapshot = service.projects.snapshot(project_id)
    visible_ids = visible_item_ids(snapshot)
    workflows_found: list[str] = []
    for item in snapshot.canvasItems:
        if item.id not in visible_ids:
            continue
        wf = parse_tag_map(item.tags).get('drama')
        if wf and wf not in workflows_found:
            workflows_found.append(wf)
    target_wf = workflow_id or (workflows_found[-1] if workflows_found else None)
    if not target_wf or target_wf not in workflows_found:
        raise storyboard_error('storyboard_timeline_missing', locale)

    requested_item_ids = set(item_ids)
    specs_by_id = {sp.id: sp for sp in snapshot.generationSpecs}
    active_refs_by_spec: dict[UUID, list] = {}
    for ref_entry in snapshot.references:
        if ref_entry.active:
            active_refs_by_spec.setdefault(ref_entry.targetSpecId, []).append(ref_entry)

    live_avail = service._live_availability_map()

    def _cfg_unavail(cfg: dict | None) -> bool:
        return service._availability_health_tier(cfg, live_avail) >= 2

    best_img_cfg = service._resolve_default_model_config('image', image_model_config_id, snapshot=snapshot)
    best_vid_cfg = service._resolve_default_model_config('video', video_model_config_id, snapshot=snapshot)
    best_img_rules = input_rules(best_img_cfg) if best_img_cfg is not None else None
    best_vid_rules = input_rules(best_vid_cfg) if best_vid_cfg is not None else None
    best_img_id = UUID(str(best_img_cfg['id'])) if (best_img_cfg and best_img_cfg.get('id')) else None
    best_vid_id = UUID(str(best_vid_cfg['id'])) if (best_vid_cfg and best_vid_cfg.get('id')) else None

    operations: list[dict] = []
    expected_versions: dict[tuple[str, UUID], ObjectVersion] = {}
    updated_spec_ids: list[str] = []
    missing_kinds: list[str] = []
    seen_specs: set[UUID] = set()

    for item in snapshot.canvasItems:
        if item.id not in visible_ids:
            continue
        tmap = parse_tag_map(item.tags)
        if tmap.get('drama') != target_wf:
            continue
        if requested_item_ids and item.id not in requested_item_ids:
            continue
        if getattr(item.binding, 'role', None) != 'generation' or getattr(item, 'locked', False):
            continue
        spec = specs_by_id.get(item.binding.objectRef.id)
        if spec is None or spec.id in seen_specs:
            continue
        seen_specs.add(spec.id)
        wf_aspect = tmap.get('drama-aspect') if tmap.get('drama-aspect') in ASPECT_DIMENSIONS else '9:16'

        if spec.kind == 'image':
            existing_cfg = service._resolve_model_config(spec.modelConfigId, 'image') if spec.modelConfigId else None
            replace_image = (
                existing_cfg is None
                or image_model_config_id is not None
                or (
                    _cfg_unavail(existing_cfg)
                    and best_img_cfg is not None
                    and not _cfg_unavail(best_img_cfg)
                )
            )
            if not replace_image:
                continue
            if best_img_id is None or best_img_cfg is None:
                if 'image' not in missing_kinds:
                    missing_kinds.append('image')
                continue
            eff_ratio = resolve_anchor_aspect_ratio(wf_aspect, best_img_rules)
            updated_params = spec.parameters.model_copy(
                update={'aspectRatio': eff_ratio, 'size': 'auto'}
            )
            if best_img_id == spec.modelConfigId and updated_params == spec.parameters:
                continue
            updated_spec = spec.model_copy(
                update={'modelConfigId': best_img_id, 'parameters': updated_params}
            )
            operations.append(
                dict(type='generationSpec.update', payload=dict(spec=updated_spec.model_dump(mode='json')))
            )
            expected_versions[('generation_spec', spec.id)] = ObjectVersion(
                objectType='generation_spec', id=spec.id, revision=spec.revision
            )
            updated_spec_ids.append(str(spec.id))

        elif spec.kind == 'video':
            existing_cfg = service._resolve_model_config(spec.modelConfigId, 'video') if spec.modelConfigId else None
            replace_video = (
                existing_cfg is None
                or video_model_config_id is not None
                or (
                    _cfg_unavail(existing_cfg)
                    and best_vid_cfg is not None
                    and not _cfg_unavail(best_vid_cfg)
                )
            )
            node_vid_cfg = best_vid_cfg if replace_video else (existing_cfg or best_vid_cfg)
            if node_vid_cfg is None:
                if 'video' not in missing_kinds:
                    missing_kinds.append('video')
                continue
            node_vid_id = UUID(str(node_vid_cfg['id'])) if node_vid_cfg.get('id') else spec.modelConfigId
            node_vid_rules = best_vid_rules if (node_vid_cfg is best_vid_cfg) else input_rules(node_vid_cfg)
            req_mode, req_ref_role = resolve_video_shot_frame_binding(node_vid_rules)
            if req_ref_role == 'reference':
                for ex_ref in active_refs_by_spec.get(spec.id, ()):
                    if ex_ref.role in {'first_frame', 'last_frame'}:
                        updated_ref = ex_ref.model_copy(update={'role': 'reference'})
                        operations.append(
                            dict(
                                type='reference.update',
                                payload=dict(reference=updated_ref.model_dump(mode='json')),
                            )
                        )
                        expected_versions[('reference', ex_ref.id)] = ObjectVersion(
                            objectType='reference', id=ex_ref.id, revision=ex_ref.revision
                        )
            param_updates: dict = {}
            if req_mode == 'reference' and spec.parameters.videoMode == 'first_frame':
                param_updates['videoMode'] = 'reference'
            if replace_video or req_mode == 'reference':
                cur_ratio = spec.parameters.aspectRatio or wf_aspect
                clip_ms = (
                    int(tmap['drama-clip-duration-ms'])
                    if tmap.get('drama-clip-duration-ms', '').isdigit()
                    else int(tmap.get('drama-duration-ms', '4000') or 4000)
                )
                cur_dur = float(spec.parameters.durationSeconds or max(1, min(60, math.ceil(clip_ms / 1000.0))))
                ad_ratio, ad_dur, ad_audio, _ = _adapt_video_parameters(cur_ratio, cur_dur, node_vid_rules)
                ad_res = resolve_default_video_resolution(node_vid_rules)
                if ad_ratio != spec.parameters.aspectRatio:
                    param_updates['aspectRatio'] = ad_ratio
                if ad_dur != spec.parameters.durationSeconds:
                    param_updates['durationSeconds'] = ad_dur
                if ad_audio != spec.parameters.generateAudio:
                    param_updates['generateAudio'] = ad_audio
                out_res = (node_vid_rules or {}).get('outputResolutions') or ()
                if spec.parameters.resolution != 'auto' and out_res and spec.parameters.resolution not in out_res:
                    param_updates['resolution'] = ad_res
                elif spec.parameters.resolution == 'auto' and ad_res != 'auto':
                    param_updates['resolution'] = ad_res
            if node_vid_id != spec.modelConfigId or param_updates:
                updated_params = (
                    spec.parameters.model_copy(update=param_updates) if param_updates else spec.parameters
                )
                updated_spec = spec.model_copy(
                    update={'modelConfigId': node_vid_id, 'parameters': updated_params}
                )
                operations.append(
                    dict(type='generationSpec.update', payload=dict(spec=updated_spec.model_dump(mode='json')))
                )
                expected_versions[('generation_spec', spec.id)] = ObjectVersion(
                    objectType='generation_spec', id=spec.id, revision=spec.revision
                )
                updated_spec_ids.append(str(spec.id))

    wf_state_name = f'wfplan-{project_id}-{target_wf}.json'
    saved_wf = service._read_state_json(wf_state_name)
    if isinstance(saved_wf, dict) and isinstance(saved_wf.get('storyboard'), dict):
        sb_dict = dict(saved_wf['storyboard'])
        style_dict = dict(sb_dict.get('style') or {})
        wf_dirty = False
        if best_img_id is not None and (
            image_model_config_id is not None
            or not style_dict.get('imageModelConfigId')
            or _cfg_unavail(service._resolve_model_config(style_dict.get('imageModelConfigId'), 'image'))
        ):
            style_dict['imageModelConfigId'] = str(best_img_id)
            wf_dirty = True
        if best_vid_id is not None and (
            video_model_config_id is not None
            or not style_dict.get('videoModelConfigId')
            or _cfg_unavail(service._resolve_model_config(style_dict.get('videoModelConfigId'), 'video'))
        ):
            style_dict['videoModelConfigId'] = str(best_vid_id)
            wf_dirty = True
        if wf_dirty:
            sb_dict['style'] = style_dict
            service._write_state_json(wf_state_name, {**saved_wf, 'storyboard': sb_dict})

    if not operations:
        return dict(
            status='noop',
            projectId=str(project_id),
            workflowId=target_wf,
            eventCursor=snapshot.eventCursor,
            updatedSpecCount=0,
            updatedSpecIds=[],
            missingModelKinds=missing_kinds,
        )

    cmd_id = operation_id or uuid4()
    batch_cmd = parse_command(
        dict(
            commandId=cmd_id,
            projectId=project_id,
            type='creation.batch',
            expectedVersions=[v.model_dump(mode='json') for v in expected_versions.values()],
            payload=dict(operations=operations),
        )
    )
    receipt = service.projects.execute(batch_cmd, session=session, source=source)
    if receipt.status == 'rejected':
        issue = receipt.issues[0]
        raise ProjectError(issue.message, 409, code=issue.code)
    return dict(
        status=receipt.status,
        projectId=str(project_id),
        workflowId=target_wf,
        eventCursor=receipt.eventCursor,
        updatedSpecCount=len(updated_spec_ids),
        updatedSpecIds=updated_spec_ids,
        missingModelKinds=missing_kinds,
        receipt=receipt.model_dump(mode='json'),
    )


def unpack_workflow_clip(
    service,
    project_id: UUID,
    *,
    workflow_id: str | None = None,
    clip_item_id: UUID | None = None,
    shot_key: str | None = None,
    storyboard: Storyboard | None = None,
    session: str | None = None,
    source: str = 'ui',
    operation_id: UUID | None = None,
    locale: str | None = None,
) -> dict:
    """Split a packed multi-shot clip canvas node into individual single-shot nodes atomically."""
    if clip_item_id is None and not (shot_key or '').strip():
        raise storyboard_error('storyboard_input', locale)

    snapshot = service.projects.snapshot(project_id)
    visible_ids = visible_item_ids(snapshot)
    items_by_id = {it.id: it for it in snapshot.canvasItems}
    specs_by_id = {sp.id: sp for sp in snapshot.generationSpecs}

    def _is_locked(target) -> bool:
        cur = target
        seen: set[UUID] = set()
        while cur is not None and cur.id not in seen:
            seen.add(cur.id)
            if getattr(cur, 'locked', False):
                return True
            cur = items_by_id.get(cur.parentId) if cur.parentId else None
        return False

    target_wf = workflow_id
    target_clip_key: str | None = None
    if clip_item_id is not None:
        cand = items_by_id.get(clip_item_id)
        if cand is None or cand.projectId != project_id or cand.id not in visible_ids:
            raise storyboard_error('storyboard_timeline_missing', locale)
        ctags = parse_tag_map(cand.tags)
        if not ctags.get('drama') or not ctags.get('drama-shot'):
            raise storyboard_error('storyboard_clip_not_packed', locale)
        if target_wf and target_wf != ctags['drama']:
            raise ProjectError(contract_text('storyboard_timeline_mismatch', locale=locale), 409, code='storyboard_timeline_mismatch')
        target_wf = ctags['drama']
        target_clip_key = ctags['drama-shot']

    workflows_found: list[str] = []
    for it in snapshot.canvasItems:
        if it.id not in visible_ids:
            continue
        wf = parse_tag_map(it.tags).get('drama')
        if wf and wf not in workflows_found:
            workflows_found.append(wf)

    if not target_wf:
        target_wf = workflows_found[-1] if workflows_found else None
    if not target_wf or target_wf not in workflows_found:
        raise storyboard_error('storyboard_timeline_missing', locale)

    requested_sk = (shot_key or '').strip()
    wf_visible_items = [
        it for it in snapshot.canvasItems
        if it.id in visible_ids and parse_tag_map(it.tags).get('drama') == target_wf
    ]

    if target_clip_key is None:
        for it in wf_visible_items:
            tm = parse_tag_map(it.tags)
            sk = tm.get('drama-shot')
            if not sk:
                continue
            subs = [k.strip() for k in tm.get('drama-subshots', '').split(',') if k.strip()]
            if sk == requested_sk or requested_sk in subs:
                target_clip_key = sk
                break
    if not target_clip_key:
        raise storyboard_error('storyboard_timeline_missing', locale)

    clip_items = [
        it for it in wf_visible_items
        if parse_tag_map(it.tags).get('drama-shot') == target_clip_key
        and parse_tag_map(it.tags).get('drama-role') in {'shot-video', 'shot-image', 'shot-audio', 'shot-text'}
    ]
    if not clip_items:
        raise storyboard_error('storyboard_timeline_missing', locale)
    if any(_is_locked(it) for it in clip_items):
        raise ProjectError(contract_text('storyboard_timeline_locked', locale=locale), 409, code='storyboard_timeline_locked')

    primary_clip_item = next(
        (it for it in clip_items if parse_tag_map(it.tags).get('drama-role') == 'shot-video'),
        clip_items[0],
    )
    clip_tmap = parse_tag_map(primary_clip_item.tags)
    sub_keys = [k.strip() for k in clip_tmap.get('drama-subshots', '').split(',') if k.strip()]
    if len(sub_keys) < 2:
        raise storyboard_error('storyboard_clip_not_packed', locale)

    sub_nums = [n.strip() for n in clip_tmap.get('drama-subshot-nums', '').split(',') if n.strip()]
    sub_durs = [int(d.strip()) for d in clip_tmap.get('drama-subshot-durs', '').split(',') if d.strip().isdigit()]

    plan = (
        storyboard
        or service._load_workflow_plan(project_id, target_wf)
        or service._load_draft_plan(project_id)
    )
    plan_shots_by_key = _build_plan_shots_lookup(plan)
    style = plan.style if (plan and plan.style) else DramaStyleSpec(stylePreset='none')
    img_cfg, vid_cfg, _ = service._resolve_style_models(plan, snapshot=snapshot)
    image_rules = input_rules(img_cfg) if img_cfg is not None and img_cfg.get('kind') == 'image' else None
    video_rules = input_rules(vid_cfg) if vid_cfg is not None and vid_cfg.get('kind') == 'video' else None
    min_ms, max_ms = storyboard_clip_bounds_ms(plan) if plan else (style.minClipDurationMs, style.maxClipDurationMs)
    vid_profile = extract_video_capability_profile(
        video_rules, image_rules, style_min_ms=min_ms, style_max_ms=max_ms, style_max_refs=style.maxReferenceImages,
    )

    eff_image_model_id: UUID | None = style.imageModelConfigId
    if eff_image_model_id is None and img_cfg is not None and img_cfg.get('id'):
        try:
            eff_image_model_id = UUID(str(img_cfg['id']))
        except ValueError:
            eff_image_model_id = None

    eff_video_model_id: UUID | None = None
    if getattr(primary_clip_item.binding, 'role', None) == 'generation':
        orig_spec = specs_by_id.get(primary_clip_item.binding.objectRef.id)
        if orig_spec is not None and orig_spec.kind == 'video':
            eff_video_model_id = orig_spec.modelConfigId
    if eff_video_model_id is None:
        eff_video_model_id = style.videoModelConfigId
    if eff_video_model_id is None and vid_cfg is not None and vid_cfg.get('id'):
        try:
            eff_video_model_id = UUID(str(vid_cfg['id']))
        except ValueError:
            eff_video_model_id = None

    discovered_aspect = (
        clip_tmap.get('drama-aspect')
        if clip_tmap.get('drama-aspect') in ASPECT_DIMENSIONS
        else style.aspectRatio
    )
    content_loc = (
        clip_tmap.get('drama-locale')
        if clip_tmap.get('drama-locale') in DRAMA_CREATION_COPY
        else (infer_drama_locale(plan.title, plan.overview, fallback=locale) if plan else 'zh-CN')
    )
    copy = DRAMA_CREATION_COPY['en-US' if content_loc == 'en-US' else 'zh-CN']
    drama_title = clip_tmap.get('drama-title') or (plan.title if plan else copy['default_drama_title'])

    anchor_item_by_key: dict[str, UUID] = {}
    wf_scene_groups: list[GroupCanvasItem] = []
    rough_cut_item: TimelineCanvasItem | None = None
    fc_placeholder_item: VideoCanvasItem | None = None
    for it in wf_visible_items:
        tm = parse_tag_map(it.tags)
        role = tm.get('drama-role')
        if role in {'character-anchor', 'scene', 'prop'} and tm.get('drama-asset'):
            anchor_item_by_key[tm['drama-asset']] = it.id
        elif role == 'scene-group' and isinstance(it, GroupCanvasItem):
            wf_scene_groups.append(it)
        elif role == 'rough-cut' and isinstance(it, TimelineCanvasItem):
            rough_cut_item = it
        elif role == 'final-cut-placeholder' and isinstance(it, VideoCanvasItem):
            fc_placeholder_item = it

    resolved_sub_shots: list[tuple[Scene | None, Shot, str]] = []
    per_sub_default_ms = max(2000, round(int(clip_tmap.get('drama-duration-ms', '6000') or 6000) / len(sub_keys)))
    for idx, sk in enumerate(sub_keys):
        found = plan_shots_by_key.get(sk)
        if found is not None:
            resolved_sub_shots.append(found)
        else:
            s_num = sub_nums[idx] if idx < len(sub_nums) else f'{idx + 1:02d}'
            s_dur = sub_durs[idx] if idx < len(sub_durs) else per_sub_default_ms
            synth_sh = Shot(
                number=s_num,
                shotKey=sk,
                durationMs=max(1000, s_dur),
                text=f'{s_num}',
                sources=(Citation(assetId=UUID(int=1), locator='L1'),),
                firstFrame=f'{s_num}',
                actionAndLanding=f'{s_num}',
            )
            resolved_sub_shots.append((None, synth_sh, sk))

    base_order = parse_order_number(clip_tmap.get('drama-order'))
    if base_order >= 9999.0:
        base_order = 1.0
    is_direct_video = clip_tmap.get('drama-direct-video') == '1' or not any(
        parse_tag_map(it.tags).get('drama-role') == 'shot-image' for it in clip_items
    )
    parent_group_id = primary_clip_item.parentId
    parent_group = next((g for g in wf_scene_groups if g.id == parent_group_id), None)

    cmd_id = operation_id or uuid4()
    seq = 0

    def next_uid(lbl: str) -> UUID:
        nonlocal seq
        seq += 1
        return uuid5(cmd_id, f'{seq}:{lbl}')

    operations: list[dict] = []
    expected_versions: dict[tuple[str, UUID], ObjectVersion] = {}

    clip_item_id_set = {it.id for it in clip_items}
    clip_spec_ids = {
        it.binding.objectRef.id
        for it in clip_items
        if getattr(it.binding, 'role', None) == 'generation'
    }
    for rf in snapshot.references:
        if not rf.active:
            continue
        src_item_id = getattr(rf.source, 'id', None)
        if rf.targetSpecId in clip_spec_ids or src_item_id in clip_item_id_set:
            operations.append(dict(type='reference.remove', payload=dict(referenceId=str(rf.id))))
            expected_versions[('reference', rf.id)] = ObjectVersion(
                objectType='reference', id=rf.id, revision=rf.revision
            )
            owner_sp = specs_by_id.get(rf.targetSpecId)
            if owner_sp is not None and owner_sp.promptContent is not None and any(
                getattr(pt, 'referenceId', None) == rf.id for pt in owner_sp.promptContent
            ):
                expected_versions[('generation_spec', owner_sp.id)] = ObjectVersion(
                    objectType='generation_spec', id=owner_sp.id, revision=owner_sp.revision
                )

    for old_it in clip_items:
        operations.append(dict(type='canvas.hide', payload=dict(itemId=str(old_it.id))))
        expected_versions[('canvas_item', old_it.id)] = ObjectVersion(
            objectType='canvas_item', id=old_it.id, revision=old_it.revision
        )

    card_w = float(primary_clip_item.width or 180.0)
    card_h = float(primary_clip_item.height or 124.0)
    c_gap = 12.0
    pad = 16.0
    hdr_h = 34.0
    row_gap = 28.0 if is_direct_video else 56.0
    pair_step_y = max(235.0, round(card_h + 111.0, 1))

    sibling_entries: list[tuple[float, str, dict[str, Any]]] = []
    if parent_group is not None:
        by_sk: dict[str, dict[str, Any]] = {}
        for it in wf_visible_items:
            if it.parentId != parent_group.id or it.id in clip_item_id_set:
                continue
            tm = parse_tag_map(it.tags)
            sk_sib = tm.get('drama-shot')
            role_sib = tm.get('drama-role')
            if not sk_sib or role_sib not in {'shot-image', 'shot-video', 'shot-audio'}:
                continue
            rec = by_sk.setdefault(sk_sib, {'order': parse_order_number(tm.get('drama-order')), 'items': {}})
            rec['items'][role_sib] = it
        for sk_sib, rec in by_sk.items():
            sibling_entries.append((rec['order'], sk_sib, {'kind': 'existing', 'items': rec['items']}))

    unpacked_entries: list[tuple[float, str, dict[str, Any]]] = []
    for sub_i, (_, sh_o, sk_o) in enumerate(resolved_sub_shots, 1):
        sub_order = round(base_order + sub_i * 0.01, 4)
        unpacked_entries.append(
            (sub_order, sk_o, {'kind': 'new', 'shot': sh_o, 'orderStr': f'{sub_order:.2f}'})
        )

    combined_slots = sorted([*sibling_entries, *unpacked_entries], key=lambda x: (x[0], x[1]))
    cols_per_row = min(5, max(1, len(combined_slots)))
    num_rows = math.ceil(len(combined_slots) / cols_per_row)
    slot_h = card_h if is_direct_video else (pair_step_y + card_h)
    row_stride = slot_h + row_gap

    slot_positions: dict[str, tuple[float, float]] = {}
    for slot_idx, (_, slot_sk, _) in enumerate(combined_slots):
        col = slot_idx % cols_per_row
        row = slot_idx // cols_per_row
        sx = round(pad + col * (card_w + c_gap), 1)
        sy = round(hdr_h + row * row_stride, 1)
        slot_positions[slot_sk] = (sx, sy)

    created_video_ids: list[str] = []
    created_image_ids: list[str] = []
    vid_mode_direct: Literal['first_frame', 'reference'] = (
        'reference' if vid_profile.directReferenceVideo else resolve_video_shot_frame_binding(video_rules)[0]
    )
    vid_ref_role_direct: Literal['first_frame', 'reference'] = (
        'reference' if vid_mode_direct == 'reference' else 'first_frame'
    )
    single_clips = {
        clip.clipKey: clip
        for clip in plan_capability_clips(
            plan, vid_profile, available_anchor_keys=set(anchor_item_by_key), max_subshots_per_clip=1,
        )
    } if plan is not None else {}

    for _, sk_o, slot_meta in unpacked_entries:
        sh_o: Shot = slot_meta['shot']
        ord_str: str = slot_meta['orderStr']
        sx, sy = slot_positions.get(sk_o, (float(primary_clip_item.position.x), float(primary_clip_item.position.y)))

        single = single_clips.get(sk_o)
        attached_ref_keys = single.attachedReferenceKeys if single else ()
        compiled = compile_clip_prompts(plan, single, locale=content_loc) if plan and single else None
        vid_prompt = compiled.videoPrompt if compiled else (sh_o.actionAndLanding or sh_o.firstFrame or sh_o.text)
        img_prompt = compiled.imagePrompt if compiled else (sh_o.firstFrame or sh_o.visualPrompt or sh_o.text)

        clip_ms = single.compileClipDurationMs if single else compute_compile_clip_duration_ms(
            sh_o.durationMs,
            min_clip_ms=vid_profile.minDurationMs,
            max_clip_ms=vid_profile.maxDurationMs,
            supported_durations_sec=vid_profile.supportedDurationsSec,
        )
        raw_dur_s = float(max(1, min(60, math.ceil(clip_ms / 1000.0))))
        vid_ratio, vid_dur_s, vid_gen_audio, _ = _adapt_video_parameters(
            discovered_aspect,
            raw_dur_s,
            video_rules,
        )
        vid_res = resolve_default_video_resolution(video_rules)
        base_tags: list[str] = [
            f'drama:{target_wf}',
            f"drama-mode:{clip_tmap.get('drama-mode') or 'progressive_workflow'}",
            f'drama-aspect:{discovered_aspect}',
            f'drama-locale:{content_loc}',
            f'drama-title:{drama_title[:80]}',
            f'drama-order:{ord_str}',
            f'drama-shot:{sk_o}',
            f'drama-subshots:{sk_o}',
            f'drama-subshot-nums:{sh_o.number}',
            f'drama-subshot-durs:{sh_o.durationMs}',
            'drama-packed:0',
            f'drama-duration-ms:{sh_o.durationMs}',
            f'drama-clip-duration-ms:{int(round(vid_dur_s * 1000))}',
        ]
        if clip_tmap.get('drama-progressive') == '1':
            base_tags.append('drama-progressive:1')
        if sh_o.segmentId:
            base_tags.append(f'drama-segment:{sh_o.segmentId}')
        if sh_o.speakerKey:
            base_tags.append(f'drama-speaker:{sh_o.speakerKey}')

        if is_direct_video:
            vid_spec_id = next_uid(f'unpack-vid-spec:{sk_o}')
            vid_item_id = next_uid(f'unpack-vid-item:{sk_o}')
            vid_refs: list[dict] = []
            for r_ord, rk in enumerate(attached_ref_keys):
                ref_role: Literal['first_frame', 'reference'] = (
                    'first_frame' if (vid_ref_role_direct == 'first_frame' and r_ord == 0) else 'reference'
                )
                if vid_ref_role_direct == 'first_frame' and r_ord > 0:
                    break
                vid_refs.append(
                    FollowingReference(
                        id=next_uid(f'unpack-vid-ref:{sk_o}:{rk}'),
                        projectId=project_id,
                        targetSpecId=vid_spec_id,
                        binding='follow_current',
                        role=ref_role,
                        order=r_ord,
                        source=FollowingSource(id=anchor_item_by_key[rk]),
                    ).model_dump(mode='json')
                )
            eff_v_mode: Literal['text', 'first_frame', 'reference'] = (
                vid_mode_direct if vid_refs else 'text'
            )
            vid_spec = VideoGenerationSpec(
                id=vid_spec_id,
                projectId=project_id,
                kind='video',
                purpose='generation',
                modelConfigId=eff_video_model_id,
                prompt=vid_prompt[:20000],
                parameters=VideoParameters(
                    videoMode=eff_v_mode,
                    aspectRatio=vid_ratio,
                    resolution=vid_res,
                    durationSeconds=vid_dur_s,
                    generateAudio=vid_gen_audio,
                ),
            )
            vid_item = VideoCanvasItem(
                id=vid_item_id,
                projectId=project_id,
                kind='video',
                title=timed(copy['video_title'].format(number=sh_o.number), sh_o.durationMs),
                parentId=parent_group_id,
                position=Point(x=sx, y=sy),
                width=card_w,
                height=card_h,
                tags=(*base_tags, 'drama-direct-video:1', 'drama-role:shot-video'),
                binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=vid_spec_id)),
            )
            operations.append(
                dict(
                    type='canvas.createGeneration',
                    payload=dict(
                        spec=vid_spec.model_dump(mode='json'),
                        item=vid_item.model_dump(mode='json'),
                        references=vid_refs,
                        positionSpace='parent' if parent_group_id else 'canvas',
                    ),
                )
            )
            created_video_ids.append(str(vid_item_id))
        else:
            img_spec_id = next_uid(f'unpack-img-spec:{sk_o}')
            img_item_id = next_uid(f'unpack-img-item:{sk_o}')
            img_refs = [
                FollowingReference(
                    id=next_uid(f'unpack-img-ref:{sk_o}:{rk}'),
                    projectId=project_id,
                    targetSpecId=img_spec_id,
                    binding='follow_current',
                    role='reference',
                    order=r_ord,
                    source=FollowingSource(id=anchor_item_by_key[rk]),
                ).model_dump(mode='json')
                for r_ord, rk in enumerate(attached_ref_keys)
            ]
            img_ratio = resolve_anchor_aspect_ratio(discovered_aspect, image_rules)
            img_spec = ImageGenerationSpec(
                id=img_spec_id,
                projectId=project_id,
                kind='image',
                purpose='generation',
                modelConfigId=eff_image_model_id,
                prompt=img_prompt[:20000],
                parameters=ImageParameters(aspectRatio=img_ratio, size='auto'),
            )
            img_item = ImageCanvasItem(
                id=img_item_id,
                projectId=project_id,
                kind='image',
                title=timed(copy['frame_title'].format(number=sh_o.number), sh_o.durationMs),
                parentId=parent_group_id,
                position=Point(x=sx, y=sy),
                width=card_w,
                height=card_h,
                tags=(*base_tags, 'drama-role:shot-image'),
                binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=img_spec_id)),
            )
            operations.append(
                dict(
                    type='canvas.createGeneration',
                    payload=dict(
                        spec=img_spec.model_dump(mode='json'),
                        item=img_item.model_dump(mode='json'),
                        references=img_refs,
                        positionSpace='parent' if parent_group_id else 'canvas',
                    ),
                )
            )
            created_image_ids.append(str(img_item_id))

            vid_mode_pair, vid_ref_role_pair = resolve_video_shot_frame_binding(video_rules)
            vid_spec_id = next_uid(f'unpack-vid-spec:{sk_o}')
            vid_item_id = next_uid(f'unpack-vid-item:{sk_o}')
            vid_ref = FollowingReference(
                id=next_uid(f'unpack-vid-ref:{sk_o}'),
                projectId=project_id,
                targetSpecId=vid_spec_id,
                binding='follow_current',
                role=vid_ref_role_pair,
                order=0,
                source=FollowingSource(id=img_item_id),
            )
            vid_spec = VideoGenerationSpec(
                id=vid_spec_id,
                projectId=project_id,
                kind='video',
                purpose='generation',
                modelConfigId=eff_video_model_id,
                prompt=vid_prompt[:20000],
                parameters=VideoParameters(
                    videoMode=vid_mode_pair,
                    aspectRatio=vid_ratio,
                    resolution=vid_res,
                    durationSeconds=vid_dur_s,
                    generateAudio=vid_gen_audio,
                ),
            )
            vid_item = VideoCanvasItem(
                id=vid_item_id,
                projectId=project_id,
                kind='video',
                title=timed(copy['video_title'].format(number=sh_o.number), sh_o.durationMs),
                parentId=parent_group_id,
                position=Point(x=sx, y=round(sy + pair_step_y, 1)),
                width=card_w,
                height=card_h,
                tags=(*base_tags, 'drama-role:shot-video'),
                binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=vid_spec_id)),
            )
            operations.append(
                dict(
                    type='canvas.createGeneration',
                    payload=dict(
                        spec=vid_spec.model_dump(mode='json'),
                        item=vid_item.model_dump(mode='json'),
                        references=[vid_ref.model_dump(mode='json')],
                        positionSpace='parent' if parent_group_id else 'canvas',
                    ),
                )
            )
            created_video_ids.append(str(vid_item_id))

    move_entries: list[dict] = []
    for _, sk_sib, sib_meta in sibling_entries:
        sx, sy = slot_positions[sk_sib]
        sib_items: dict[str, Any] = sib_meta['items']
        if is_direct_video and 'video' in sib_items:
            v_it = sib_items['video']
        else:
            v_it = None
        for r_name, r_it in sib_items.items():
            if getattr(r_it, 'locked', False):
                continue
            ty = sy if (is_direct_video or r_name == 'shot-image') else round(sy + pair_step_y, 1)
            if abs(float(r_it.position.x) - sx) > 0.5 or abs(float(r_it.position.y) - ty) > 0.5:
                move_entries.append(
                    dict(
                        itemId=str(r_it.id),
                        position=Point(x=sx, y=ty).model_dump(mode='json'),
                        positionSpace='parent' if r_it.parentId else 'canvas',
                    )
                )
                expected_versions[('canvas_item', r_it.id)] = ObjectVersion(
                    objectType='canvas_item', id=r_it.id, revision=r_it.revision
                )
        _ = v_it

    if parent_group is not None and not getattr(parent_group, 'locked', False):
        tgt_w = max(float(parent_group.width), round(pad * 2 + cols_per_row * card_w + max(0, cols_per_row - 1) * c_gap, 1))
        tgt_h = max(float(parent_group.height), round(hdr_h + num_rows * slot_h + max(0, num_rows - 1) * row_gap + pad, 1))
        upd_payload: dict[str, Any] = {'itemId': str(parent_group.id)}
        if tgt_w > float(parent_group.width) + 0.5:
            upd_payload['width'] = tgt_w
        if tgt_h > float(parent_group.height) + 0.5:
            upd_payload['height'] = tgt_h
        if len(upd_payload) > 1:
            operations.append(dict(type='canvas.update', payload=upd_payload))
            expected_versions[('canvas_item', parent_group.id)] = ObjectVersion(
                objectType='canvas_item', id=parent_group.id, revision=parent_group.revision
            )

        ordered_groups = sorted(wf_scene_groups, key=lambda g: (g.position.y, g.position.x))
        running_y = float(ordered_groups[0].position.y) if ordered_groups else 0.0
        max_right_x = 0.0
        swim_gap = 34.0
        for grp in ordered_groups:
            gw = tgt_w if grp.id == parent_group.id else float(grp.width)
            gh = tgt_h if grp.id == parent_group.id else float(grp.height)
            gx = float(grp.position.x)
            gy = float(grp.position.y)
            if grp.id != parent_group.id and not getattr(grp, 'locked', False) and running_y > gy + 0.5:
                gy = round(running_y, 1)
                move_entries.append(
                    dict(
                        itemId=str(grp.id),
                        position=Point(x=gx, y=gy).model_dump(mode='json'),
                        positionSpace='canvas',
                    )
                )
                expected_versions[('canvas_item', grp.id)] = ObjectVersion(
                    objectType='canvas_item', id=grp.id, revision=grp.revision
                )
            max_right_x = max(max_right_x, gx + gw)
            running_y = max(gy, running_y) + gh + swim_gap

        min_tl_x = round(max_right_x + 72.0, 1)
        if rough_cut_item is not None and not getattr(rough_cut_item, 'locked', False) and float(rough_cut_item.position.x) < min_tl_x - 0.5:
            delta_x = round(min_tl_x - float(rough_cut_item.position.x), 1)
            move_entries.append(
                dict(
                    itemId=str(rough_cut_item.id),
                    position=Point(x=min_tl_x, y=float(rough_cut_item.position.y)).model_dump(mode='json'),
                    positionSpace='canvas',
                )
            )
            expected_versions[('canvas_item', rough_cut_item.id)] = ObjectVersion(
                objectType='canvas_item', id=rough_cut_item.id, revision=rough_cut_item.revision
            )
            if fc_placeholder_item is not None and not getattr(fc_placeholder_item, 'locked', False):
                move_entries.append(
                    dict(
                        itemId=str(fc_placeholder_item.id),
                        position=Point(
                            x=round(float(fc_placeholder_item.position.x) + delta_x, 1),
                            y=float(fc_placeholder_item.position.y),
                        ).model_dump(mode='json'),
                        positionSpace='canvas',
                    )
                )
                expected_versions[('canvas_item', fc_placeholder_item.id)] = ObjectVersion(
                    objectType='canvas_item', id=fc_placeholder_item.id, revision=fc_placeholder_item.revision
                )

    if move_entries:
        operations.append(dict(type='canvas.move', payload=dict(items=move_entries)))

    batch_cmd = parse_command(
        dict(
            commandId=cmd_id,
            projectId=project_id,
            type='creation.batch',
            expectedVersions=[v.model_dump(mode='json') for v in expected_versions.values()],
            payload=dict(operations=operations),
        )
    )
    receipt = service.projects.execute(batch_cmd, session=session, source=source)
    if receipt.status == 'rejected':
        issue = receipt.issues[0]
        raise ProjectError(issue.message, 409, code=issue.code)

    wf_state_name = f'wfplan-{project_id}-{target_wf}.json'
    saved_wf = service._read_state_json(wf_state_name) or {'workflowId': target_wf}
    existing_unpacked = list(saved_wf.get('unpackedShotKeys') or ())
    for sk_u in sub_keys:
        if sk_u not in existing_unpacked:
            existing_unpacked.append(sk_u)
    if plan is not None and 'storyboard' not in saved_wf:
        saved_wf['storyboard'] = plan.model_dump(mode='json')
    saved_wf['unpackedShotKeys'] = existing_unpacked
    service._write_state_json(wf_state_name, saved_wf)

    persisted_snap = service.projects.snapshot(project_id)
    created_all_ids = [*created_image_ids, *created_video_ids]
    readback = verify_place_artifact_readback(
        persisted_snap,
        expected_meta={'workflowId': target_wf},
        mode='progressive_workflow' if is_direct_video else 'workbench_workflow',
        expected_item_ids=created_all_ids,
        locale=content_loc,
    )

    return dict(
        status=receipt.status,
        projectId=str(project_id),
        workflowId=target_wf,
        eventCursor=receipt.eventCursor,
        unpackedClipKey=target_clip_key,
        unpackedClipItemId=str(primary_clip_item.id),
        subShotKeys=[sk for _, _, sk in resolved_sub_shots],
        createdShotCount=len(resolved_sub_shots),
        createdVideoItemIds=created_video_ids,
        createdImageItemIds=created_image_ids,
        createdItemIds=created_all_ids,
        readbackVerification=readback.model_dump(mode='json'),
        receipt=receipt.model_dump(mode='json'),
    )
