"""Stage 4c Timeline & Local FFmpeg Final-Cut Projection for Short Drama (including multi-shot sub-window subtitle & super timing)."""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re
import shutil
from typing import Any
from uuid import UUID, uuid4, uuid5

from filelock import FileLock

from opendirector.application.creation.creation_canvas import asset_ref, current_asset, visible_item_ids
from opendirector.application.creation.drama_workflow_ops import parse_order_number, parse_tag_map
from opendirector.domain.creation.base import ObjectVersion, Point, digest
from opendirector.domain.creation.canvas import (
    EditorBinding,
    EditorRef,
    TextCanvasItem,
    TimelineCanvasItem,
    VideoCanvasItem,
)
from opendirector.domain.creation.commands import TimelinePublishRender, parse_command
from opendirector.domain.creation.contract_messages import contract_text
from opendirector.domain.creation.drama_diagnostics import verify_timeline_artifact_readback
from opendirector.domain.creation.drama_registry import (
    ASPECT_DIMENSIONS,
    DRAMA_CREATION_COPY,
    DramaAspectRatio,
    infer_drama_locale,
)
from opendirector.domain.creation.drama_script import (
    Citation,
    Shot,
    Storyboard,
    effective_shot_key,
    extract_shot_dialogue,
    storyboard_error,
)
from opendirector.domain.creation.editors import (
    EditorInputConnection,
    TimelineClip,
    TimelineData,
    TimelineDocument,
    TimelineFontResource,
    TimelineResource,
    TimelineTextBackground,
    TimelineTextOverlay,
    TimelineTextStroke,
    TimelineTextStyle,
    TimelineTrack,
    timeline_duration,
)
from opendirector.domain.creation.project import ProjectSnapshot
from opendirector.domain.projects import ProjectError
from opendirector.installation import default_timeline_font
from opendirector.media.processing import Workspace, _run as _ffmpeg_run, video_info
from opendirector.ports.files import AssetFileWrite
from opendirector.ports.gateway import gateway

import json

_CITATION_FOOTNOTE_RE = re.compile(r'^\[\d+\]\s+\S+')


def find_existing_default_font(snapshot: ProjectSnapshot):
    font_path = default_timeline_font()
    if not font_path.is_file():
        raise ProjectError('未找到内置默认字幕字体。', 409, code='timeline_bundled_font_unavailable')
    font_fingerprint = 'sha256:' + sha256(font_path.read_bytes()).hexdigest()
    return next(
        (
            asset
            for asset in snapshot.assets
            if asset.kind == 'file'
            and (
                asset.fingerprint == font_fingerprint
                or (asset.name == font_path.name and asset.metadata.mimeType in {'font/otf', 'font/ttf'})
            )
        ),
        None,
    )


def ensure_default_font_asset(
    service,
    project_id: UUID,
    snapshot: ProjectSnapshot,
    *,
    session: str | None,
    source: str,
    operation_id: UUID,
):
    existing = find_existing_default_font(snapshot)
    if existing is not None:
        return existing, snapshot

    font_path = default_timeline_font()
    font_fingerprint = 'sha256:' + sha256(font_path.read_bytes()).hexdigest()
    handle = uuid5(operation_id, 'default-timeline-font-upload')
    service.assets.stage_output(project_id, handle, font_path.name, font_path, expected_kind='file')
    import_cmd = parse_command(
        dict(
            commandId=uuid5(operation_id, 'default-timeline-font-import'),
            projectId=project_id,
            type='asset.import',
            payload=dict(uploadHandle=handle, name=font_path.name, expectedKind='file'),
        )
    )
    receipt = service.assets.register(import_cmd, session=session, source=source, trusted_upload=True)
    if receipt.status == 'rejected':
        issue = receipt.issues[0]
        raise ProjectError(issue.message, 409, code=issue.code)
    refreshed = service.projects.snapshot(project_id)
    registered = next(
        (a for a in refreshed.assets if a.kind == 'file' and a.fingerprint == font_fingerprint),
        None,
    )
    if registered is None:
        raise ProjectError('默认字幕字体登记失败。', 500)
    return registered, refreshed


def sync_request_fingerprint(
    timeline_item_id: UUID | None,
    workflow_id: str | None,
    aspect_ratio: DramaAspectRatio | None,
    title: str | None,
    storyboard: Storyboard | None,
) -> str:
    payload = {
        'timelineItemId': str(timeline_item_id) if timeline_item_id else None,
        'workflowId': workflow_id or None,
        'aspectRatio': aspect_ratio or None,
        'title': title or None,
        'storyboardDigest': digest(storyboard) if storyboard is not None else None,
    }
    return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def read_canvas_shot_dialogue(
    service,
    project_id: UUID,
    text_item: TextCanvasItem | None,
    fallback_shot: Shot | None,
) -> str:
    if fallback_shot is not None and (fallback_shot.dialogueSpec is not None or fallback_shot.dialogue is not None):
        return extract_shot_dialogue(fallback_shot)
    if text_item is None:
        return extract_shot_dialogue(fallback_shot) if fallback_shot is not None else ''
    tmap = parse_tag_map(text_item.tags)
    raw_text = ''
    if text_item.binding.role == 'empty':
        if tmap.get('drama-dialogue') == 'empty':
            raw_manual = text_item.binding.manualText or ''
            lines_check = [ln for ln in raw_manual.splitlines() if not _CITATION_FOOTNOTE_RE.match(ln.strip())]
            if lines_check:
                synth_check = Shot(
                    number='01',
                    durationMs=1000,
                    text='\n'.join(lines_check),
                    sources=(Citation(assetId=UUID(int=1), locator='L1'),),
                )
                return extract_shot_dialogue(synth_check)
            return ''
        raw_text = text_item.binding.manualText or ''
    elif text_item.binding.role == 'material' and text_item.binding.objectRef.kind == 'text':
        try:
            loaded = service.assets.read_text(project_id, text_item.binding.objectRef.assetId)
            raw_text = loaded if isinstance(loaded, str) else ''
        except ProjectError:
            raw_text = ''
    content_lines = [line for line in raw_text.splitlines() if not _CITATION_FOOTNOTE_RE.match(line.strip())]
    cleaned_body = '\n'.join(content_lines).strip()
    if not cleaned_body:
        return ''
    synthetic = Shot(
        number='01',
        durationMs=1000,
        text=cleaned_body,
        sources=(Citation(assetId=UUID(int=1), locator='L1'),),
    )
    return extract_shot_dialogue(synthetic)


def resolve_sync_target_and_shots(
    service,
    project_id: UUID,
    snapshot: ProjectSnapshot,
    *,
    timeline_item_id: UUID | None,
    workflow_id: str | None,
    storyboard: Storyboard | None,
    locale: str | None,
) -> dict:
    visible_ids = visible_item_ids(snapshot)
    items_by_id = {item.id: item for item in snapshot.canvasItems}
    specs_by_id = {spec.id: spec for spec in snapshot.generationSpecs}

    def is_locked_or_ancestor_locked(target) -> bool:
        cur = target
        seen: set[UUID] = set()
        while cur is not None and cur.id not in seen:
            seen.add(cur.id)
            if getattr(cur, 'locked', False):
                return True
            cur = items_by_id.get(cur.parentId) if cur.parentId else None
        return False

    workflows_found: list[str] = []
    for item in snapshot.canvasItems:
        if item.id not in visible_ids:
            continue
        tmap = parse_tag_map(item.tags)
        wf = tmap.get('drama')
        if wf and wf not in workflows_found:
            workflows_found.append(wf)

    target_timeline_item: TimelineCanvasItem | None = None
    target_wf: str | None = None

    if timeline_item_id is not None:
        candidate = items_by_id.get(timeline_item_id)
        if candidate is None or candidate.projectId != project_id:
            raise storyboard_error('storyboard_timeline_missing')
        if not isinstance(candidate, TimelineCanvasItem):
            raise ProjectError(contract_text('storyboard_timeline_invalid'), 422, code='storyboard_timeline_invalid')
        if candidate.id not in visible_ids:
            raise ProjectError(contract_text('storyboard_timeline_invalid'), 409, code='storyboard_timeline_invalid')
        cand_tags = parse_tag_map(candidate.tags)
        tl_wf = cand_tags.get('drama')
        if cand_tags.get('drama-role') != 'rough-cut' or not tl_wf:
            raise ProjectError(contract_text('storyboard_timeline_invalid'), 422, code='storyboard_timeline_invalid')
        if workflow_id is not None and workflow_id != tl_wf:
            raise ProjectError(contract_text('storyboard_timeline_mismatch'), 409, code='storyboard_timeline_mismatch')
        if is_locked_or_ancestor_locked(candidate):
            raise ProjectError(contract_text('storyboard_timeline_locked'), 409, code='storyboard_timeline_locked')
        target_wf = tl_wf
        target_timeline_item = candidate
    else:
        if workflow_id is not None:
            if workflow_id not in workflows_found:
                raise storyboard_error('storyboard_timeline_missing')
            target_wf = workflow_id
        else:
            if not workflows_found:
                raise storyboard_error('storyboard_timeline_missing')
            if len(workflows_found) > 1:
                raise ProjectError(
                    contract_text('storyboard_workflow_ambiguous'),
                    409,
                    code='storyboard_workflow_ambiguous',
                )
            target_wf = workflows_found[0]

        matching_rough_cuts = [
            item
            for item in snapshot.canvasItems
            if item.id in visible_ids
            and isinstance(item, TimelineCanvasItem)
            and parse_tag_map(item.tags).get('drama') == target_wf
            and parse_tag_map(item.tags).get('drama-role') == 'rough-cut'
        ]
        if len(matching_rough_cuts) > 1:
            raise ProjectError(
                contract_text('storyboard_workflow_ambiguous'),
                409,
                code='storyboard_workflow_ambiguous',
            )
        if matching_rough_cuts:
            target_timeline_item = matching_rough_cuts[0]
            if is_locked_or_ancestor_locked(target_timeline_item):
                raise ProjectError(
                    contract_text('storyboard_timeline_locked'),
                    409,
                    code='storyboard_timeline_locked',
                )

    discovered_aspect: str | None = None
    discovered_locale: str | None = None
    overview_title: str | None = None
    shot_groups: dict[str, dict] = {}
    max_bottom = 0.0
    min_left = 0.0
    max_right = 0.0
    min_top = 0.0
    found_bounds = False
    source_versions: list[ObjectVersion] = []
    seen_versions: set[tuple[str, UUID]] = set()

    def record_ver(obj_type: str, obj_id: UUID, rev: int):
        vk = (obj_type, obj_id)
        if vk not in seen_versions:
            seen_versions.add(vk)
            source_versions.append(ObjectVersion(objectType=obj_type, id=obj_id, revision=rev))

    for item in snapshot.canvasItems:
        if item.id not in visible_ids:
            continue
        tmap = parse_tag_map(item.tags)
        if tmap.get('drama') != target_wf:
            continue
        if not discovered_aspect and tmap.get('drama-aspect') in ASPECT_DIMENSIONS:
            discovered_aspect = tmap['drama-aspect']
        if not discovered_locale and tmap.get('drama-locale') in DRAMA_CREATION_COPY:
            discovered_locale = tmap['drama-locale']
        role = tmap.get('drama-role')
        if role == 'overview':
            overview_title = item.title
        elif not overview_title and tmap.get('drama-title'):
            overview_title = tmap['drama-title']
        if item.parentId is None and role not in {'rough-cut', 'final-cut-placeholder'}:
            bottom = item.position.y + item.height
            right = item.position.x + item.width
            max_bottom = max(max_bottom, bottom) if found_bounds else bottom
            max_right = max(max_right, right) if found_bounds else right
            min_left = item.position.x if not found_bounds else min(min_left, item.position.x)
            min_top = item.position.y if not found_bounds else min(min_top, item.position.y)
            found_bounds = True
        shot_key = tmap.get('drama-shot')
        if shot_key and role in {'shot-text', 'shot-image', 'shot-video', 'shot-audio'}:
            record_ver('canvas_item', item.id, item.revision)
            if getattr(item.binding, 'role', None) == 'generation':
                sp = specs_by_id.get(item.binding.objectRef.id)
                if sp is not None:
                    record_ver('generation_spec', sp.id, sp.revision)
            sub_keys = [k.strip() for k in tmap.get('drama-subshots', '').split(',') if k.strip()]
            sub_durs = [int(d.strip()) for d in tmap.get('drama-subshot-durs', '').split(',') if d.strip().isdigit()]
            entry = shot_groups.setdefault(
                shot_key,
                {
                    'shotKey': shot_key,
                    'order': parse_order_number(tmap.get('drama-order')),
                    'durationMs': int(tmap.get('drama-duration-ms', '4000'))
                    if tmap.get('drama-duration-ms', '').isdigit()
                    else 4000,
                    'subShotKeys': sub_keys or [shot_key],
                    'subShotDurs': sub_durs,
                    'text': None,
                    'image': None,
                    'video': None,
                    'audio': None,
                },
            )
            if sub_keys and len(entry['subShotKeys']) < len(sub_keys):
                entry['subShotKeys'] = sub_keys
            if sub_durs and not entry['subShotDurs']:
                entry['subShotDurs'] = sub_durs
            entry[role.removeprefix('shot-')] = item

    if not shot_groups:
        raise ProjectError(contract_text('storyboard_timeline_empty'), 409, code='storyboard_timeline_empty')

    plan_shots_by_key: dict[str, Shot] = {}
    plan_order: dict[str, int] = {}
    saved_meta_plan = storyboard or service._load_workflow_plan(project_id, target_wf)
    if saved_meta_plan is not None:
        idx = 0
        for sc in saved_meta_plan.scenes:
            for sh in sc.shots:
                idx += 1
                eff_key = effective_shot_key(sh, idx)
                plan_shots_by_key[eff_key] = sh
                plan_order[eff_key] = idx
                if sh.shotKey:
                    plan_shots_by_key[sh.shotKey] = sh
                    plan_order.setdefault(sh.shotKey, idx)

    if storyboard is not None:
        filtered_values: list[dict] = []
        for entry in shot_groups.values():
            matched_orders = [plan_order[k] for k in entry['subShotKeys'] if k in plan_order]
            if entry['shotKey'] in plan_order:
                matched_orders.append(plan_order[entry['shotKey']])
            if matched_orders:
                filtered_values.append({**entry, 'order': float(min(matched_orders))})
        ordered_shots = (
            sorted(filtered_values, key=lambda e: (e['order'], e['shotKey']))
            if filtered_values
            else sorted(shot_groups.values(), key=lambda e: (e['order'], e['shotKey']))
        )
    else:
        ordered_shots = sorted(shot_groups.values(), key=lambda entry: (entry['order'], entry['shotKey']))

    existing_doc: TimelineDocument | None = None
    if target_timeline_item is not None:
        doc_found = next(
            (
                d
                for d in snapshot.editorDocuments
                if d.id == target_timeline_item.binding.objectRef.id
                and d.kind == 'timeline'
                and d.projectId == project_id
            ),
            None,
        )
        if doc_found is None:
            raise storyboard_error('storyboard_timeline_missing')
        existing_doc = doc_found

    content_locale = (
        discovered_locale
        if discovered_locale in DRAMA_CREATION_COPY
        else infer_drama_locale(
            storyboard.title if storyboard else None,
            overview_title,
            fallback=locale,
        )
    )

    return {
        'targetWf': target_wf,
        'targetTimelineItem': target_timeline_item,
        'existingDoc': existing_doc,
        'discoveredAspect': discovered_aspect,
        'contentLocale': content_locale,
        'orderedShots': ordered_shots,
        'planShotsByKey': plan_shots_by_key,
        'minLeft': min_left,
        'maxBottom': max_bottom,
        'maxRight': max_right,
        'minTop': min_top,
        'foundBounds': found_bounds,
        'sourceVersions': source_versions,
    }


def sync_drama_timeline(
    service,
    project_id: UUID,
    *,
    timeline_item_id: UUID | None = None,
    workflow_id: str | None = None,
    aspect_ratio: DramaAspectRatio | None = None,
    title: str | None = None,
    storyboard: Storyboard | None = None,
    session: str | None = None,
    source: str = 'ui',
    operation_id: UUID | None = None,
    locale: str | None = None,
) -> dict:
    req_fp = sync_request_fingerprint(timeline_item_id, workflow_id, aspect_ratio, title, storyboard)
    if operation_id is not None:
        prior_sync = service._lookup_sync_receipt(project_id, operation_id)
        if prior_sync is not None:
            if prior_sync.get('requestFingerprint') != req_fp:
                raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict')
            return dict(prior_sync['response'])

    cmd_id = operation_id or uuid4()
    mem_lock = service._project_sync_mem_lock(project_id)
    file_lock = (
        FileLock(gateway().child(service._state_dir, f'{project_id}.sync.lock'), timeout=10)
        if service._state_dir is not None
        else None
    )

    def _run_locked() -> dict:
        if operation_id is not None:
            prior_inside = service._lookup_sync_receipt(project_id, operation_id)
            if prior_inside is not None:
                if prior_inside.get('requestFingerprint') != req_fp:
                    raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict')
                return dict(prior_inside['response'])

        snapshot = service.projects.snapshot(project_id)
        ctx = resolve_sync_target_and_shots(
            service,
            project_id,
            snapshot,
            timeline_item_id=timeline_item_id,
            workflow_id=workflow_id,
            storyboard=storyboard,
            locale=locale,
        )

        def _collect_pending_rows(snap: ProjectSnapshot, cur_ctx: dict, cur_fps: int) -> tuple[list[dict], bool]:
            rows: list[dict] = []
            need_font = False
            plan_map: dict[str, Shot] = cur_ctx['planShotsByKey']
            for entry in cur_ctx['orderedShots']:
                s_key = entry['shotKey']
                sub_keys: list[str] = list(entry.get('subShotKeys') or [s_key])
                sub_durs: list[int] = list(entry.get('subShotDurs') or [])
                plan_shot = plan_map.get(s_key)

                sub_beats: list[dict[str, Any]] = []
                if len(sub_keys) >= 2:
                    for sb_idx, sub_k in enumerate(sub_keys):
                        sub_sh = plan_map.get(sub_k)
                        w_ms = (
                            sub_sh.durationMs
                            if sub_sh is not None
                            else (sub_durs[sb_idx] if sb_idx < len(sub_durs) else max(1000, entry['durationMs'] // len(sub_keys)))
                        )
                        dlg_s = extract_shot_dialogue(sub_sh) if sub_sh is not None else ''
                        ov_s = (sub_sh.overlayText or '').strip() if sub_sh is not None else ''
                        ov_cont_s = bool(sub_sh.overlayContinueFromPrev) if sub_sh is not None else False
                        sub_beats.append(
                            {
                                'subKey': sub_k,
                                'durationMs': max(200, w_ms),
                                'dialogue': dlg_s,
                                'overlayText': ov_s,
                                'overlayContinueFromPrev': ov_cont_s,
                            }
                        )
                    dur_ms = sum(b['durationMs'] for b in sub_beats)
                else:
                    single_k = sub_keys[0] if sub_keys else s_key
                    single_sh = plan_shot or plan_map.get(single_k)
                    dur_ms = single_sh.durationMs if single_sh is not None else entry['durationMs']
                    dlg_single = read_canvas_shot_dialogue(service, project_id, entry['text'], single_sh)
                    ov_single = (single_sh.overlayText or '').strip() if single_sh is not None else ''
                    ov_cont_single = bool(single_sh.overlayContinueFromPrev) if single_sh is not None else False
                    sub_beats.append(
                        {
                            'subKey': s_key,
                            'durationMs': max(200, dur_ms),
                            'dialogue': dlg_single,
                            'overlayText': ov_single,
                            'overlayContinueFromPrev': ov_cont_single,
                        }
                    )

                planned_dur_s = max(1.0 / cur_fps, dur_ms / 1000.0)
                vid_item = entry['video']
                img_item = entry['image']
                aud_item = entry['audio']
                txt_item = entry['text']

                vid_asset = current_asset(snap, vid_item) if vid_item is not None else None
                if vid_asset is not None and vid_asset.kind != 'video':
                    vid_asset = None
                img_asset = current_asset(snap, img_item) if img_item is not None else None
                if img_asset is not None and img_asset.kind != 'image':
                    img_asset = None
                aud_asset = current_asset(snap, aud_item) if aud_item is not None else None
                if aud_asset is not None and aud_asset.kind != 'audio':
                    aud_asset = None

                if (vid_asset is not None or img_asset is not None) and any(
                    b['dialogue'] or b['overlayText'] for b in sub_beats
                ):
                    need_font = True

                shot_label = (
                    plan_shot.number
                    if plan_shot is not None
                    else (
                        vid_item.title.split('·')[0].strip()
                        if vid_item and vid_item.title
                        else txt_item.title.split('·')[0].strip()
                        if txt_item and txt_item.title
                        else img_item.title.split('·')[0].strip()
                        if img_item and img_item.title
                        else s_key
                    )
                )
                rows.append(
                    dict(
                        shotKey=s_key,
                        shotNumber=shot_label,
                        plannedDurS=planned_dur_s,
                        videoAsset=vid_asset,
                        imageAsset=img_asset,
                        audioAsset=aud_asset,
                        subBeats=sub_beats,
                    )
                )
            return rows, need_font

        existing_doc_pre: TimelineDocument | None = ctx['existingDoc']
        existing_has_content = existing_doc_pre is not None and (
            any(bool(tr.clips) for tr in existing_doc_pre.data.tracks) or bool(existing_doc_pre.data.overlays)
        )
        fps_pre = existing_doc_pre.data.fps if existing_doc_pre is not None else 24
        pending_shot_rows, any_overlay_needed = _collect_pending_rows(snapshot, ctx, fps_pre)
        if existing_has_content and not any(
            r['videoAsset'] is not None or r['imageAsset'] is not None for r in pending_shot_rows
        ):
            raise ProjectError(contract_text('storyboard_timeline_empty'), 409, code='storyboard_timeline_empty')

        font_asset = find_existing_default_font(snapshot) if any_overlay_needed else None
        if any_overlay_needed and font_asset is None:
            if source in {'ui', 'agent'}:
                service.projects.verify_session(project_id, session)
            font_asset, _ = ensure_default_font_asset(
                service, project_id, snapshot, session=session, source=source, operation_id=cmd_id
            )
            snapshot = service.projects.snapshot(project_id)
            ctx = resolve_sync_target_and_shots(
                service,
                project_id,
                snapshot,
                timeline_item_id=timeline_item_id,
                workflow_id=workflow_id,
                storyboard=storyboard,
                locale=locale,
            )
            existing_doc_re: TimelineDocument | None = ctx['existingDoc']
            existing_re_has_content = existing_doc_re is not None and (
                any(bool(tr.clips) for tr in existing_doc_re.data.tracks) or bool(existing_doc_re.data.overlays)
            )
            fps_re = existing_doc_re.data.fps if existing_doc_re is not None else 24
            pending_shot_rows, any_overlay_needed = _collect_pending_rows(snapshot, ctx, fps_re)
            if existing_re_has_content and not any(
                r['videoAsset'] is not None or r['imageAsset'] is not None for r in pending_shot_rows
            ):
                raise ProjectError(contract_text('storyboard_timeline_empty'), 409, code='storyboard_timeline_empty')
            font_asset = find_existing_default_font(snapshot) if any_overlay_needed else None

        target_wf: str = ctx['targetWf']
        target_timeline_item: TimelineCanvasItem | None = ctx['targetTimelineItem']
        existing_doc: TimelineDocument | None = ctx['existingDoc']
        discovered_aspect: str | None = ctx['discoveredAspect']
        content_locale: str = ctx['contentLocale']
        copy = DRAMA_CREATION_COPY['en-US' if content_locale == 'en-US' else 'zh-CN']

        effective_aspect: DramaAspectRatio = (
            aspect_ratio
            or (storyboard.style.aspectRatio if storyboard and storyboard.style else None)
            or (discovered_aspect if discovered_aspect in ASPECT_DIMENSIONS else None)
            or '9:16'
        )  # type: ignore[assignment]
        if existing_doc is not None and aspect_ratio is None:
            width, height = existing_doc.data.width, existing_doc.data.height
            for ar_k, ar_dims in ASPECT_DIMENSIONS.items():
                if ar_dims == (width, height):
                    effective_aspect = ar_k  # type: ignore[assignment]
                    break
        else:
            width, height = ASPECT_DIMENSIONS[effective_aspect]
        fps = existing_doc.data.fps if existing_doc is not None else 24

        if existing_doc is not None and target_timeline_item is not None:
            tl_doc_id = existing_doc.id
            tl_item_id = target_timeline_item.id
        else:
            tl_doc_id = uuid5(cmd_id, 'drama-rough-cut-document')
            tl_item_id = uuid5(cmd_id, 'drama-rough-cut-item')

        ledger = service._load_rough_cut_ledger(project_id, tl_doc_id)
        ledger_visual: dict[str, dict] = dict(ledger.get('visualClips') or {})
        ledger_audio: dict[str, dict] = dict(ledger.get('audioClips') or {})
        ledger_overlays: dict[str, dict] = dict(ledger.get('overlays') or {})
        ledger_screen_overlays: dict[str, dict] = dict(ledger.get('screenOverlays') or {})

        existing_visual_track = (
            next((tr for tr in existing_doc.data.tracks if tr.kind == 'visual'), None)
            if existing_doc is not None
            else None
        )
        existing_dialogue_track = (
            next((tr for tr in existing_doc.data.tracks if tr.id == 'track-dialogue'), None)
            if existing_doc is not None
            else None
        )
        existing_overflow_track = (
            next((tr for tr in existing_doc.data.tracks if tr.id == 'track-dialogue-auto'), None)
            if existing_doc is not None
            else None
        )
        existing_visual_clips: dict[str, TimelineClip] = (
            {cl.id: cl for cl in existing_visual_track.clips} if existing_visual_track is not None else {}
        )
        existing_audio_clips: dict[str, TimelineClip] = {}
        for tr_a in (existing_dialogue_track, existing_overflow_track):
            if tr_a is not None:
                for cl in tr_a.clips:
                    existing_audio_clips[cl.id] = cl
        existing_overlays_by_id: dict[str, TimelineTextOverlay] = (
            {ov.id: ov for ov in existing_doc.data.overlays} if existing_doc is not None else {}
        )

        default_font_id = f"f-{uuid5(tl_doc_id, 'default-font')}"
        imported_by_key: OrderedDict[tuple, TimelineResource] = OrderedDict()
        if existing_doc is not None:
            for res in existing_doc.data.importedAssets:
                rk = (str(res.asset.assetId), res.asset.revision, res.asset.fingerprint, res.asset.kind)
                imported_by_key[rk] = res

        def register_resource(asset, label_title: str) -> TimelineResource:
            aref = asset_ref(asset)
            rk = (str(aref.assetId), aref.revision, aref.fingerprint, aref.kind)
            if rk in imported_by_key:
                return imported_by_key[rk]
            res = TimelineResource(
                asset=aref,
                title=(label_title or asset.name)[:255],
                durationSeconds=asset.metadata.durationSeconds,
            )
            imported_by_key[rk] = res
            return res

        active_v_clips_in_order: list[tuple[dict, str, str, TimelineClip]] = []
        missing_shot_rows: dict[str, dict] = {}
        video_clip_count = 0
        animatic_clip_count = 0
        next_ledger_visual: dict[str, dict] = {}

        for row in pending_shot_rows:
            s_key = row['shotKey']
            base_uuid = uuid5(tl_doc_id, s_key)
            v_clip_id = f'v-{base_uuid}'
            vid_asset = row['videoAsset']
            img_asset = row['imageAsset']
            aud_asset = row['audioAsset']
            planned_dur_s = row['plannedDurS']
            prior_clip = existing_visual_clips.get(v_clip_id)
            base_v_rec = ledger_visual.get(v_clip_id)
            base_v_clip = base_v_rec.get('clip') if isinstance(base_v_rec, dict) else None
            user_edited_v = (
                prior_clip is not None
                and base_v_clip is not None
                and prior_clip.model_dump(mode='json') != base_v_clip
            )

            if vid_asset is not None:
                visual_source = 'video'
                res = register_resource(vid_asset, copy['clip_video_suffix'].format(number=row['shotNumber']))
                prior_speed = prior_clip.speed if prior_clip is not None else 1.0
                prior_vol = prior_clip.volume if prior_clip is not None else 1.0
                prior_muted = prior_clip.muted if prior_clip is not None else False
                actual_dur = vid_asset.metadata.durationSeconds
                out_pt = min(planned_dur_s * prior_speed, actual_dur) if (actual_dur and actual_dur > 0) else planned_dur_s
                out_pt = max(1.0 / fps, round(out_pt, 6))
                if (
                    prior_clip is not None
                    and prior_clip.resource.asset == res.asset
                    and (user_edited_v or abs(prior_clip.outPoint - out_pt) < 1e-6)
                ):
                    v_clip = prior_clip
                else:
                    v_clip = TimelineClip(
                        id=v_clip_id,
                        resource=res,
                        start=None,
                        inPoint=0.0,
                        outPoint=out_pt,
                        speed=prior_speed,
                        volume=prior_vol,
                        muted=prior_muted,
                    )
                video_clip_count += 1
                active_v_clips_in_order.append((row, visual_source, v_clip_id, v_clip))
                next_ledger_visual[v_clip_id] = {
                    'shotKey': s_key,
                    'clip': base_v_clip if (user_edited_v and prior_clip.resource.asset == res.asset) else v_clip.model_dump(mode='json'),
                }
            elif img_asset is not None:
                visual_source = 'image'
                res = register_resource(img_asset, copy['clip_frame_suffix'].format(number=row['shotNumber']))
                aud_dur = aud_asset.metadata.durationSeconds if aud_asset is not None else None
                target_out = max(planned_dur_s, aud_dur) if (aud_dur and aud_dur > planned_dur_s) else planned_dur_s
                target_out = max(1.0 / fps, round(target_out, 6))
                if prior_clip is not None and prior_clip.resource.asset == res.asset and (
                    user_edited_v or ((aud_dur is None or prior_clip.outPoint >= aud_dur - 1e-6) and abs(prior_clip.outPoint - target_out) < 1e-6)
                ):
                    v_clip = prior_clip
                else:
                    prior_vol = prior_clip.volume if prior_clip is not None else 1.0
                    prior_muted = prior_clip.muted if prior_clip is not None else False
                    v_clip = TimelineClip(
                        id=v_clip_id,
                        resource=res,
                        start=None,
                        inPoint=0.0,
                        outPoint=target_out,
                        speed=1.0,
                        volume=prior_vol,
                        muted=prior_muted,
                    )
                animatic_clip_count += 1
                active_v_clips_in_order.append((row, visual_source, v_clip_id, v_clip))
                next_ledger_visual[v_clip_id] = {
                    'shotKey': s_key,
                    'clip': base_v_clip if (user_edited_v and prior_clip.resource.asset == res.asset) else v_clip.model_dump(mode='json'),
                }
            else:
                missing_shot_rows[s_key] = row

        active_v_id_set = {item[2] for item in active_v_clips_in_order}
        historical_v_ids = set(ledger_visual.keys()) | active_v_id_set

        visual_clips: list[TimelineClip] = []
        if existing_visual_track is not None and existing_visual_track.clips:
            leading_manual: list[TimelineClip] = []
            attached_after: OrderedDict[str, list[TimelineClip]] = OrderedDict()
            current_anchor: str | None = None
            for cl in existing_visual_track.clips:
                if cl.id in historical_v_ids:
                    if cl.id not in active_v_id_set:
                        b_rec = ledger_visual.get(cl.id)
                        b_clip = b_rec.get('clip') if isinstance(b_rec, dict) else None
                        if b_clip is not None and cl.model_dump(mode='json') != b_clip:
                            if current_anchor is None:
                                leading_manual.append(cl)
                            else:
                                attached_after.setdefault(current_anchor, []).append(cl)
                            continue
                    current_anchor = cl.id
                    attached_after.setdefault(cl.id, [])
                else:
                    if current_anchor is None:
                        leading_manual.append(cl)
                    else:
                        attached_after.setdefault(current_anchor, []).append(cl)

            visual_clips.extend(leading_manual)
            emitted_anchors: set[str] = set()
            for _, _, v_id, v_clip in active_v_clips_in_order:
                visual_clips.append(v_clip)
                emitted_anchors.add(v_id)
                if v_id in attached_after:
                    visual_clips.extend(attached_after[v_id])
            for anc_id, extra_manual in attached_after.items():
                if anc_id not in emitted_anchors and extra_manual:
                    visual_clips.extend(extra_manual)
        else:
            visual_clips = [item[3] for item in active_v_clips_in_order]

        clip_windows: dict[str, tuple[float, float]] = {}
        v_cursor = 0.0
        for idx_cl, cl in enumerate(visual_clips):
            c_start = v_cursor
            c_end = c_start + cl.duration()
            v_cursor = c_end
            if cl.id in active_v_id_set:
                span_end = c_end
                j = idx_cl + 1
                while j < len(visual_clips):
                    nxt_cl = visual_clips[j]
                    if nxt_cl.id not in historical_v_ids and nxt_cl.resource.asset == cl.resource.asset:
                        span_end += nxt_cl.duration()
                        j += 1
                    else:
                        break
                clip_windows[cl.id] = (c_start, span_end)

        active_a_ids = {f"a-{uuid5(tl_doc_id, r['shotKey'])}" for r in pending_shot_rows}
        historical_a_ids = set(ledger_audio.keys()) | active_a_ids
        preserved_same_track_audio: list[TimelineClip] = []
        if existing_dialogue_track is not None:
            for cl in existing_dialogue_track.clips:
                if cl.id not in historical_a_ids:
                    preserved_same_track_audio.append(cl)
                elif cl.id not in active_a_ids:
                    b_arec = ledger_audio.get(cl.id)
                    b_aclip = b_arec.get('clip') if isinstance(b_arec, dict) else None
                    if b_aclip is not None and cl.model_dump(mode='json') != b_aclip:
                        preserved_same_track_audio.append(cl)

        dialogue_clips: list[TimelineClip] = list(preserved_same_track_audio)
        overflow_dialogue_clips: list[TimelineClip] = [
            cl
            for cl in (existing_overflow_track.clips if existing_overflow_track is not None else ())
            if cl.id not in historical_a_ids
        ]
        next_ledger_audio: dict[str, dict] = {}

        def _overlaps_any(clips_list: list[TimelineClip], s_t: float, e_t: float) -> bool:
            for existing_cl in clips_list:
                ex_s = existing_cl.start or 0.0
                ex_e = ex_s + existing_cl.duration()
                if s_t < ex_e - 1e-6 and ex_s < e_t - 1e-6:
                    return True
            return False

        subtitle_font_size = 44.0 if width <= 1080 else 48.0
        default_subtitle_style = TimelineTextStyle(
            fontSize=subtitle_font_size,
            color='#FFFFFF',
            align='center',
            lineHeight=1.3,
            background=TimelineTextBackground(color='#000000', opacity=0.45, padding=12.0),
            stroke=TimelineTextStroke(color='#000000', width=3.0),
        )

        active_o_ids = {
            f"s-{uuid5(tl_doc_id, b['subKey'])}"
            for r in pending_shot_rows
            for b in r['subBeats']
        }
        historical_o_ids = set(ledger_overlays.keys()) | active_o_ids
        managed_overlays: list[TimelineTextOverlay] = []
        next_ledger_overlays: dict[str, dict] = {}
        shots_report: list[dict] = []
        timed_sub_beats_for_screen: list[dict[str, Any]] = []

        active_v_lookup = {item[0]['shotKey']: item for item in active_v_clips_in_order}
        for row in pending_shot_rows:
            s_key = row['shotKey']
            if s_key in missing_shot_rows or s_key not in active_v_lookup:
                shots_report.append(
                    dict(
                        shotKey=s_key,
                        shotNumber=row['shotNumber'],
                        visualSource='missing',
                        visualClipId=None,
                        audioClipId=None,
                        overlayId=None,
                        startSeconds=0.0,
                        durationSeconds=0.0,
                    )
                )
                timed_sub_beats_for_screen.append({'missing': True})
                continue

            _, visual_source, v_clip_id, _ = active_v_lookup[s_key]
            start_s, end_s = clip_windows[v_clip_id]
            clip_dur = max(1.0 / fps, end_s - start_s)

            base_uuid = uuid5(tl_doc_id, s_key)
            a_clip_id = f'a-{base_uuid}'
            aud_asset = row['audioAsset']

            emitted_audio_id: str | None = None
            if aud_asset is not None:
                a_res = register_resource(aud_asset, copy['clip_audio_suffix'].format(number=row['shotNumber']))
                prior_a = existing_audio_clips.get(a_clip_id)
                base_a_rec = ledger_audio.get(a_clip_id)
                base_a_clip = base_a_rec.get('clip') if isinstance(base_a_rec, dict) else None
                user_edited_a = (
                    prior_a is not None
                    and base_a_clip is not None
                    and prior_a.model_dump(mode='json') != base_a_clip
                )
                if prior_a is not None and prior_a.resource.asset == a_res.asset and user_edited_a:
                    cand_a = prior_a.model_copy(update={'start': round(start_s, 6)})
                else:
                    a_total = aud_asset.metadata.durationSeconds or clip_dur
                    a_out = round(min(a_total, clip_dur), 6)
                    cand_a = None
                    if a_out >= 1.0 / fps:
                        a_vol = prior_a.volume if prior_a is not None else 1.0
                        a_muted = prior_a.muted if prior_a is not None else False
                        a_speed = prior_a.speed if (prior_a is not None and prior_a.resource.asset == a_res.asset) else 1.0
                        cand_a = TimelineClip(
                            id=a_clip_id,
                            resource=a_res,
                            start=round(start_s, 6),
                            inPoint=0.0,
                            outPoint=a_out,
                            speed=a_speed,
                            volume=a_vol,
                            muted=a_muted,
                        )
                if cand_a is not None:
                    c_a_start = cand_a.start or 0.0
                    c_a_end = c_a_start + cand_a.duration()
                    if not _overlaps_any(dialogue_clips, c_a_start, c_a_end):
                        dialogue_clips.append(cand_a)
                        emitted_audio_id = a_clip_id
                    elif not _overlaps_any(overflow_dialogue_clips, c_a_start, c_a_end):
                        overflow_dialogue_clips.append(cand_a)
                        emitted_audio_id = a_clip_id
                    if emitted_audio_id:
                        next_ledger_audio[a_clip_id] = {
                            'shotKey': s_key,
                            'clip': base_a_clip if (user_edited_a and prior_a.resource.asset == a_res.asset) else cand_a.model_dump(mode='json'),
                        }

            sub_beats: list[dict[str, Any]] = row['subBeats']
            total_w_ms = max(1, sum(int(b['durationMs']) for b in sub_beats))
            sub_cursor = start_s
            emitted_overlay_ids: list[str] = []

            for sb_i, sb in enumerate(sub_beats):
                sub_start = sub_cursor
                if sb_i == len(sub_beats) - 1:
                    sub_end = end_s
                else:
                    sub_end = min(end_s, start_s + (end_s - start_s) * (sum(int(x['durationMs']) for x in sub_beats[: sb_i + 1]) / total_w_ms))
                sub_cursor = sub_end

                timed_sub_beats_for_screen.append(
                    {
                        'missing': False,
                        'subKey': sb['subKey'],
                        'start': sub_start,
                        'end': sub_end,
                        'overlayText': sb['overlayText'],
                        'overlayContinueFromPrev': sb['overlayContinueFromPrev'],
                    }
                )

                dialogue_txt = sb['dialogue']
                o_id = f"s-{uuid5(tl_doc_id, sb['subKey'])}"
                if dialogue_txt and (sub_end - sub_start) >= (1.0 / fps):
                    clean_sub = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]+', ' ', dialogue_txt).strip()
                    if clean_sub:
                        prior_ov = existing_overlays_by_id.get(o_id)
                        base_o_rec = ledger_overlays.get(o_id)
                        base_ov_dict = base_o_rec.get('overlay') if isinstance(base_o_rec, dict) else None
                        base_dlg = base_o_rec.get('dialogue') if isinstance(base_o_rec, dict) else None

                        chosen_font_id = (
                            prior_ov.fontId
                            if (prior_ov is not None and existing_doc is not None and any(f.id == prior_ov.fontId for f in existing_doc.data.fonts))
                            else default_font_id
                        )
                        if chosen_font_id != default_font_id or font_asset is not None:
                            chosen_style = prior_ov.style if prior_ov is not None else default_subtitle_style
                            chosen_x = prior_ov.x if prior_ov is not None else 0.08
                            chosen_y = prior_ov.y if prior_ov is not None else 0.82
                            chosen_mw = prior_ov.maxWidth if prior_ov is not None else 0.84
                            if (
                                prior_ov is not None
                                and base_ov_dict is not None
                                and prior_ov.text != base_ov_dict.get('text')
                                and base_dlg == clean_sub
                            ):
                                chosen_text = prior_ov.text
                            else:
                                chosen_text = clean_sub[:500]

                            ov_obj = TimelineTextOverlay(
                                id=o_id,
                                start=round(sub_start, 6),
                                end=round(sub_end, 6),
                                text=chosen_text,
                                x=chosen_x,
                                y=chosen_y,
                                maxWidth=chosen_mw,
                                fontId=chosen_font_id,
                                style=chosen_style,
                            )
                            managed_overlays.append(ov_obj)
                            emitted_overlay_ids.append(o_id)
                            next_ledger_overlays[o_id] = {
                                'shotKey': sb['subKey'],
                                'dialogue': clean_sub,
                                'overlay': (
                                    base_ov_dict
                                    if (prior_ov is not None and base_ov_dict is not None and prior_ov.model_dump(mode='json') != base_ov_dict and base_dlg == clean_sub)
                                    else ov_obj.model_dump(mode='json')
                                ),
                            }

            shots_report.append(
                dict(
                    shotKey=s_key,
                    shotNumber=row['shotNumber'],
                    visualSource=visual_source,
                    visualClipId=v_clip_id,
                    audioClipId=emitted_audio_id,
                    overlayId=emitted_overlay_ids[0] if emitted_overlay_ids else None,
                    overlayIds=emitted_overlay_ids,
                    startSeconds=round(start_s, 6),
                    durationSeconds=round(clip_dur, 6),
                )
            )

        screen_font_size = 34.0 if width <= 1080 else 38.0
        default_screen_overlay_style = TimelineTextStyle(
            fontSize=screen_font_size,
            color='#F4F6FA',
            align='center',
            lineHeight=1.28,
            background=TimelineTextBackground(color='#0E1015', opacity=0.52, padding=10.0),
            stroke=TimelineTextStroke(color='#000000', width=2.0),
        )
        screen_spans: list[dict[str, Any]] = []
        current_screen_span: dict[str, Any] | None = None
        for tsb in timed_sub_beats_for_screen:
            if tsb.get('missing'):
                current_screen_span = None
                continue
            ov_txt = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]+', ' ', tsb.get('overlayText') or '').strip()
            ov_cont = bool(tsb.get('overlayContinueFromPrev'))
            if ov_cont and current_screen_span is not None:
                current_screen_span['end'] = tsb['end']
            elif ov_txt:
                current_screen_span = {
                    'anchorShotKey': tsb['subKey'],
                    'text': ov_txt,
                    'start': tsb['start'],
                    'end': tsb['end'],
                }
                screen_spans.append(current_screen_span)
            else:
                current_screen_span = None

        managed_screen_overlays: list[TimelineTextOverlay] = []
        next_ledger_screen_overlays: dict[str, dict] = {}
        active_screen_o_ids: set[str] = set()
        for span in screen_spans:
            if (span['end'] - span['start']) < (1.0 / fps):
                continue
            ot_id = f"ot-{uuid5(tl_doc_id, span['anchorShotKey'])}"
            active_screen_o_ids.add(ot_id)
            prior_ot = existing_overlays_by_id.get(ot_id)
            base_ot_rec = ledger_screen_overlays.get(ot_id)
            base_ot_dict = base_ot_rec.get('overlay') if isinstance(base_ot_rec, dict) else None
            base_ot_txt = base_ot_rec.get('overlayText') if isinstance(base_ot_rec, dict) else None
            chosen_font_id = (
                prior_ot.fontId
                if (prior_ot is not None and existing_doc is not None and any(f.id == prior_ot.fontId for f in existing_doc.data.fonts))
                else default_font_id
            )
            if chosen_font_id != default_font_id or font_asset is not None:
                chosen_style = prior_ot.style if prior_ot is not None else default_screen_overlay_style
                chosen_x = prior_ot.x if prior_ot is not None else 0.08
                chosen_y = prior_ot.y if prior_ot is not None else 0.14
                chosen_mw = prior_ot.maxWidth if prior_ot is not None else 0.84
                if (
                    prior_ot is not None
                    and base_ot_dict is not None
                    and prior_ot.text != base_ot_dict.get('text')
                    and base_ot_txt == span['text']
                ):
                    chosen_text = prior_ot.text
                else:
                    chosen_text = span['text'][:500]
                ot_obj = TimelineTextOverlay(
                    id=ot_id,
                    start=round(span['start'], 6),
                    end=round(span['end'], 6),
                    text=chosen_text,
                    x=chosen_x,
                    y=chosen_y,
                    maxWidth=chosen_mw,
                    fontId=chosen_font_id,
                    style=chosen_style,
                )
                managed_screen_overlays.append(ot_obj)
                next_ledger_screen_overlays[ot_id] = {
                    'shotKey': span['anchorShotKey'],
                    'overlayText': span['text'],
                    'overlay': (
                        base_ot_dict
                        if (prior_ot is not None and base_ot_dict is not None and prior_ot.model_dump(mode='json') != base_ot_dict and base_ot_txt == span['text'])
                        else ot_obj.model_dump(mode='json')
                    ),
                }

        historical_screen_o_ids = set(ledger_screen_overlays.keys()) | active_screen_o_ids
        all_historical_managed_o_ids = historical_o_ids | historical_screen_o_ids
        all_active_managed_o_ids = active_o_ids | active_screen_o_ids

        preserved_overlays: list[TimelineTextOverlay] = []
        if existing_doc is not None:
            for ov in existing_doc.data.overlays:
                if ov.id not in all_historical_managed_o_ids:
                    preserved_overlays.append(ov)
                elif ov.id not in all_active_managed_o_ids:
                    b_orec = ledger_overlays.get(ov.id) or ledger_screen_overlays.get(ov.id)
                    b_ov = b_orec.get('overlay') if isinstance(b_orec, dict) else None
                    default_y = 0.14 if ov.id.startswith('ot-') else 0.82
                    if b_ov is not None:
                        same_as_base = (
                            ov.text == b_ov.get('text')
                            and ov.style.model_dump(mode='json') == b_ov.get('style')
                            and abs(ov.x - float(b_ov.get('x', 0.08))) < 1e-6
                            and abs(ov.y - float(b_ov.get('y', default_y))) < 1e-6
                            and abs(ov.maxWidth - float(b_ov.get('maxWidth', 0.84))) < 1e-6
                        )
                        if not same_as_base:
                            preserved_overlays.append(ov)

        all_overlays = (*managed_overlays, *managed_screen_overlays, *preserved_overlays)
        dialogue_clips_sorted = tuple(sorted(dialogue_clips, key=lambda c: c.start or 0.0))
        overflow_clips_sorted = tuple(sorted(overflow_dialogue_clips, key=lambda c: c.start or 0.0))

        v_track_obj = TimelineTrack(
            id=existing_visual_track.id if existing_visual_track is not None else 'track-visual',
            kind='visual',
            title=existing_visual_track.title if existing_visual_track is not None else copy['visual_track_title'],
            muted=existing_visual_track.muted if existing_visual_track is not None else False,
            clips=tuple(visual_clips),
        )
        d_track_obj = TimelineTrack(
            id='track-dialogue',
            kind='audio',
            title=existing_dialogue_track.title if existing_dialogue_track is not None else copy['dialogue_track_title'],
            muted=existing_dialogue_track.muted if existing_dialogue_track is not None else False,
            clips=dialogue_clips_sorted,
        )
        overflow_track_obj = (
            TimelineTrack(
                id='track-dialogue-auto',
                kind='audio',
                title=(
                    existing_overflow_track.title
                    if existing_overflow_track is not None
                    else copy['overflow_dialogue_track_title']
                ),
                muted=existing_overflow_track.muted if existing_overflow_track is not None else False,
                clips=overflow_clips_sorted,
            )
            if (overflow_clips_sorted or existing_overflow_track is not None)
            else None
        )

        if existing_doc is not None:
            assembled_tracks: list[TimelineTrack] = []
            placed_d = False
            placed_ovf = False
            for tr in existing_doc.data.tracks:
                if tr.kind == 'visual':
                    assembled_tracks.append(v_track_obj)
                elif tr.id == 'track-dialogue':
                    assembled_tracks.append(d_track_obj)
                    placed_d = True
                elif tr.id == 'track-dialogue-auto':
                    if overflow_track_obj is not None:
                        assembled_tracks.append(overflow_track_obj)
                    placed_ovf = True
                else:
                    assembled_tracks.append(tr)
            if not placed_d:
                assembled_tracks.insert(1 if assembled_tracks else 0, d_track_obj)
            if not placed_ovf and overflow_track_obj is not None:
                assembled_tracks.append(overflow_track_obj)
            tracks = tuple(assembled_tracks)
        else:
            tracks = (
                (v_track_obj, d_track_obj, overflow_track_obj)
                if overflow_track_obj is not None
                else (v_track_obj, d_track_obj)
            )

        fonts_by_id: OrderedDict[str, TimelineFontResource] = OrderedDict()
        if existing_doc is not None:
            for f_res in existing_doc.data.fonts:
                fonts_by_id[f_res.id] = f_res
        if font_asset is not None and any(ov.fontId == default_font_id for ov in all_overlays):
            fonts_by_id[default_font_id] = TimelineFontResource(
                id=default_font_id,
                title=font_asset.name,
                asset=asset_ref(font_asset),
            )

        new_data = TimelineData(
            fps=fps,
            width=width,
            height=height,
            tracks=tracks,
            importedAssets=tuple(imported_by_key.values()),
            fonts=tuple(fonts_by_id.values()),
            overlays=all_overlays,
        )

        total_audio_count = len(dialogue_clips_sorted) + len(overflow_clips_sorted)

        if existing_doc is not None and target_timeline_item is not None:
            clip_assets_by_id = {
                cl.id: cl.resource.asset
                for tr in new_data.tracks
                for cl in tr.clips
            }
            retained_connections: tuple[EditorInputConnection, ...] = tuple(
                conn
                for conn in existing_doc.inputConnections
                if clip_assets_by_id.get(conn.slotId) == conn.asset
            )
            updated_doc = TimelineDocument(
                id=existing_doc.id,
                projectId=project_id,
                revision=existing_doc.revision,
                inputConnections=retained_connections,
                kind='timeline',
                data=new_data,
            )
            if existing_doc.data == new_data and existing_doc.inputConnections == retained_connections:
                noop_dur_sec = round(timeline_duration(new_data), 6)
                noop_readback = verify_timeline_artifact_readback(
                    snapshot,
                    timeline_doc_id=tl_doc_id,
                    timeline_item_id=tl_item_id,
                    expected_visual_clips=visual_clips,
                    expected_overlays=managed_overlays,
                    expected_duration_sec=noop_dur_sec,
                    locale=content_locale,
                )
                noop_resp = dict(
                    status='noop',
                    projectId=str(project_id),
                    eventCursor=snapshot.eventCursor,
                    timelineItemId=str(tl_item_id),
                    timelineEditorId=str(tl_doc_id),
                    timelineRevision=existing_doc.revision,
                    aspectRatio=effective_aspect,
                    width=width,
                    height=height,
                    fps=fps,
                    durationSeconds=noop_dur_sec,
                    visualClipCount=len(visual_clips),
                    videoClipCount=video_clip_count,
                    animaticImageClipCount=animatic_clip_count,
                    audioClipCount=total_audio_count,
                    subtitleOverlayCount=len(managed_overlays),
                    screenOverlayCount=len(managed_screen_overlays),
                    shots=shots_report,
                    readbackVerification=noop_readback.model_dump(mode='json'),
                    receipt=None,
                )
                if operation_id is not None:
                    service._remember_sync_receipt(project_id, operation_id, req_fp, noop_resp)
                return noop_resp

            save_cmd = parse_command(
                dict(
                    commandId=cmd_id,
                    projectId=project_id,
                    type='editor.save',
                    expectedVersions=[
                        ObjectVersion(
                            objectType='editor_document',
                            id=existing_doc.id,
                            revision=existing_doc.revision,
                        ).model_dump(mode='json'),
                        ObjectVersion(
                            objectType='canvas_item',
                            id=target_timeline_item.id,
                            revision=target_timeline_item.revision,
                        ).model_dump(mode='json'),
                    ],
                    payload=dict(document=updated_doc.model_dump(mode='json')),
                )
            )
            receipt = service.canvas.execute(save_cmd, session=session, source=source)
        else:
            new_doc = TimelineDocument(
                id=tl_doc_id,
                projectId=project_id,
                kind='timeline',
                data=new_data,
            )
            tl_tags = tuple(
                tag
                for tag in (
                    f'drama:{target_wf}' if target_wf else None,
                    f'drama-aspect:{effective_aspect}',
                    f'drama-locale:{content_locale}',
                    'drama-role:rough-cut',
                )
                if tag is not None
            )
            tl_pos = Point(
                x=round(ctx['maxRight'] + 72.0, 1) if ctx['foundBounds'] else 0.0,
                y=round(((ctx['minTop'] + ctx['maxBottom']) / 2.0) - 74.0, 1) if ctx['foundBounds'] else 0.0,
            )
            tl_title = (title or copy['rough_cut_title']).strip()[:255]
            new_item = TimelineCanvasItem(
                id=tl_item_id,
                projectId=project_id,
                kind='timeline',
                title=tl_title,
                position=tl_pos,
                tags=tl_tags,
                binding=EditorBinding(role='editor', objectRef=EditorRef(id=tl_doc_id, kind='timeline')),
            )
            expected_create_versions = [
                ObjectVersion(
                    objectType='project',
                    id=project_id,
                    revision=snapshot.project.revision,
                ).model_dump(mode='json'),
                *(v.model_dump(mode='json') for v in ctx['sourceVersions']),
            ]
            create_cmd = parse_command(
                dict(
                    commandId=cmd_id,
                    projectId=project_id,
                    type='creation.batch',
                    expectedVersions=expected_create_versions,
                    payload=dict(
                        operations=[
                            dict(type='editor.create', payload=dict(document=new_doc.model_dump(mode='json'))),
                            dict(type='canvas.show', payload=dict(item=new_item.model_dump(mode='json'), positionSpace='canvas')),
                        ]
                    ),
                )
            )
            receipt = service.canvas.execute(create_cmd, session=session, source=source)

        if receipt.status == 'rejected':
            issue = receipt.issues[0]
            status_code = 409 if issue.code in {'revision_conflict', 'preview_expired'} else 422
            raise ProjectError(issue.message, status_code, code=issue.code)

        committed_rev = next(
            (v.revision for v in receipt.changed if v.objectType == 'editor_document' and v.id == tl_doc_id),
            (existing_doc.revision + 1) if existing_doc is not None else 1,
        )

        service._save_rough_cut_ledger(
            project_id,
            tl_doc_id,
            {
                'workflowId': target_wf,
                'visualClips': next_ledger_visual,
                'audioClips': next_ledger_audio,
                'overlays': next_ledger_overlays,
                'screenOverlays': next_ledger_screen_overlays,
            },
        )

        persisted_tl_snap = service.projects.snapshot(project_id)
        applied_dur_sec = round(timeline_duration(new_data), 6)
        tl_readback = verify_timeline_artifact_readback(
            persisted_tl_snap,
            timeline_doc_id=tl_doc_id,
            timeline_item_id=tl_item_id,
            expected_visual_clips=visual_clips,
            expected_overlays=managed_overlays,
            expected_duration_sec=applied_dur_sec,
            locale=content_locale,
        )

        applied_resp = dict(
            status=receipt.status,
            projectId=str(project_id),
            eventCursor=receipt.eventCursor,
            timelineItemId=str(tl_item_id),
            timelineEditorId=str(tl_doc_id),
            timelineRevision=committed_rev,
            aspectRatio=effective_aspect,
            width=width,
            height=height,
            fps=fps,
            durationSeconds=applied_dur_sec,
            visualClipCount=len(visual_clips),
            videoClipCount=video_clip_count,
            animaticImageClipCount=animatic_clip_count,
            audioClipCount=total_audio_count,
            subtitleOverlayCount=len(managed_overlays),
            screenOverlayCount=len(managed_screen_overlays),
            shots=shots_report,
            readbackVerification=tl_readback.model_dump(mode='json'),
            receipt=receipt.model_dump(mode='json'),
        )
        service._remember_sync_receipt(project_id, cmd_id, req_fp, applied_resp)
        return applied_resp

    with mem_lock:
        if file_lock is not None:
            with file_lock:
                return _run_locked()
        return _run_locked()


def render_subtitle_overlay_png(
    out_png: Path,
    *,
    width: int,
    height: int,
    overlay: TimelineTextOverlay,
    font_path: Path | None,
) -> bool:
    """Render a transparent RGBA subtitle overlay PNG using Pillow + bundled CJK font (zero libfreetype dependency)."""
    text = (overlay.text or '').strip()
    if not text:
        return False
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return False

    canvas_img = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas_img)
    font_px = max(18, min(96, int(round(overlay.style.fontSize))))
    font_obj = None
    if font_path is not None and font_path.is_file():
        try:
            font_obj = ImageFont.truetype(str(font_path), font_px)
        except OSError:
            font_obj = None
    if font_obj is None:
        font_obj = ImageFont.load_default()

    max_box_w = max(120, int(round(width * max(0.25, min(0.92, float(overlay.maxWidth))))))
    wrapped_lines: list[str] = []
    for para in text.splitlines():
        p = para.strip()
        if not p:
            continue
        cur = ''
        for ch in p:
            cand = cur + ch
            bbox = draw.textbbox((0, 0), cand, font=font_obj)
            if cur and (bbox[2] - bbox[0]) > max_box_w:
                wrapped_lines.append(cur)
                cur = ch
            else:
                cur = cand
        if cur:
            wrapped_lines.append(cur)
    if not wrapped_lines:
        return False

    line_metrics = [draw.textbbox((0, 0), ln, font=font_obj) for ln in wrapped_lines]
    line_widths = [m[2] - m[0] for m in line_metrics]
    line_heights = [max(font_px, m[3] - m[1]) for m in line_metrics]
    line_gap = max(4, int(round(font_px * max(0.15, float(overlay.style.lineHeight) - 1.0))))
    block_w = max(line_widths)
    block_h = sum(line_heights) + max(0, len(wrapped_lines) - 1) * line_gap

    center_x = int(round((float(overlay.x) + float(overlay.maxWidth) / 2.0) * width))
    base_y = int(round(float(overlay.y) * height))
    top_y = max(12, min(height - block_h - 16, base_y))
    left_x = max(12, min(width - block_w - 12, center_x - block_w // 2))

    pad_px = int(round(overlay.style.background.padding)) if overlay.style.background else 12
    bg_alpha = (
        max(0, min(235, int(round(float(overlay.style.background.opacity) * 255))))
        if overlay.style.background
        else 115
    )
    if bg_alpha > 0:
        rect = (
            max(4, left_x - pad_px),
            max(4, top_y - max(6, pad_px // 2)),
            min(width - 4, left_x + block_w + pad_px),
            min(height - 4, top_y + block_h + max(6, pad_px // 2)),
        )
        draw.rounded_rectangle(rect, radius=12, fill=(14, 16, 21, bg_alpha))

    stroke_w = max(1, min(4, int(round(overlay.style.stroke.width)))) if overlay.style.stroke else 2
    cur_y = top_y
    for ln, lw, lh in zip(wrapped_lines, line_widths, line_heights):
        lx = max(8, center_x - lw // 2)
        draw.text(
            (lx, cur_y),
            ln,
            font=font_obj,
            fill=(255, 255, 255, 255),
            stroke_width=stroke_w,
            stroke_fill=(0, 0, 0, 225),
        )
        cur_y += lh + line_gap

    canvas_img.save(out_png, format='PNG')
    return True


def render_drama_final_cut(
    service,
    project_id: UUID,
    *,
    timeline_item_id: UUID | None = None,
    workflow_id: str | None = None,
    aspect_ratio: DramaAspectRatio | None = None,
    title: str | None = None,
    storyboard: Storyboard | None = None,
    session: str | None = None,
    source: str = 'ui',
    operation_id: UUID | None = None,
    locale: str | None = None,
) -> dict:
    """Sync the rough-cut Timeline, assemble clips + burned-in subtitles via local $0 FFmpeg, and publish the final cut."""
    def render() -> dict:
        return _render_final_cut(
            service, project_id, timeline_item_id=timeline_item_id, workflow_id=workflow_id,
            aspect_ratio=aspect_ratio, title=title, storyboard=storyboard, session=session,
            source=source, cmd_id=operation_id or uuid4(), locale=locale,
        )

    if operation_id is None:
        return render()

    receipt_id = uuid5(operation_id, 'drama-final-cut-receipt')
    fingerprint = 'render:' + sync_request_fingerprint(timeline_item_id, workflow_id, aspect_ratio, title, storyboard)
    lock = (
        FileLock(gateway().child(service._state_dir, f'{project_id}.{receipt_id}.render.lock'), timeout=10)
        if service._state_dir is not None
        else service._project_sync_mem_lock(uuid5(project_id, 'drama-final-cut'))
    )
    with lock:
        prior = service._lookup_sync_receipt(project_id, receipt_id)
        if prior is not None:
            if prior.get('requestFingerprint') != fingerprint:
                raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict')
            return deepcopy(prior['response'])
        response = render()
        service._remember_sync_receipt(project_id, receipt_id, fingerprint, deepcopy(response))
        return response


def _render_final_cut(
    service,
    project_id: UUID,
    *,
    timeline_item_id: UUID | None,
    workflow_id: str | None,
    aspect_ratio: DramaAspectRatio | None,
    title: str | None,
    storyboard: Storyboard | None,
    session: str | None,
    source: str,
    cmd_id: UUID,
    locale: str | None,
) -> dict:
    missing = [tool for tool in ('ffmpeg', 'ffprobe') if not shutil.which(tool)]
    if missing:
        raise storyboard_error('storyboard_render_ffmpeg_missing', locale, tools=', '.join(missing))

    sync_res = sync_drama_timeline(
        service,
        project_id,
        timeline_item_id=timeline_item_id,
        workflow_id=workflow_id,
        aspect_ratio=aspect_ratio,
        storyboard=storyboard,
        session=session,
        source=source,
        locale=locale,
    )
    if int(sync_res.get('visualClipCount') or 0) <= 0:
        raise storyboard_error('storyboard_render_empty', locale)

    tl_item_uuid = UUID(str(sync_res['timelineItemId']))
    tl_doc_uuid = UUID(str(sync_res['timelineEditorId']))
    snapshot = service.projects.snapshot(project_id)
    visible_ids = visible_item_ids(snapshot)
    items_by_id = {it.id: it for it in snapshot.canvasItems}
    assets_by_id = {a.id: a for a in snapshot.assets}

    tl_item = items_by_id.get(tl_item_uuid)
    tl_doc = next(
        (d for d in snapshot.editorDocuments if d.id == tl_doc_uuid and d.kind == 'timeline'),
        None,
    )
    if tl_item is None or not isinstance(tl_item, TimelineCanvasItem) or tl_doc is None:
        raise storyboard_error('storyboard_timeline_missing', locale)

    if tl_doc.revision != sync_res['timelineRevision']:
        raise ProjectError(
            contract_text('revision_conflict', current=tl_doc.revision, expected=sync_res['timelineRevision']),
            409,
            code='revision_conflict',
        )

    tl_tags = parse_tag_map(tl_item.tags)
    target_wf = workflow_id or tl_tags.get('drama')
    eff_aspect = sync_res.get('aspectRatio') or tl_tags.get('drama-aspect') or '9:16'
    content_loc = tl_tags.get('drama-locale') if tl_tags.get('drama-locale') in DRAMA_CREATION_COPY else None
    if content_loc is None:
        content_loc = infer_drama_locale(title, storyboard.title if storyboard else None, fallback=locale)
    copy = DRAMA_CREATION_COPY['en-US' if content_loc == 'en-US' else 'zh-CN']

    plan = storyboard or (service._load_workflow_plan(project_id, target_wf) if target_wf else None)
    discovered_wf_title: str | None = plan.title if plan else None
    placeholder_item: VideoCanvasItem | None = None
    for it in snapshot.canvasItems:
        if it.id not in visible_ids:
            continue
        tm = parse_tag_map(it.tags)
        if target_wf and tm.get('drama') != target_wf:
            continue
        if not discovered_wf_title and tm.get('drama-title'):
            discovered_wf_title = tm['drama-title']
        if tm.get('drama-role') == 'overview' and not discovered_wf_title:
            discovered_wf_title = re.sub(r'\s*·\s*\d+(?:\.\d+)?\s*s$', '', it.title).strip() or it.title
        if tm.get('drama-role') == 'final-cut-placeholder' and isinstance(it, VideoCanvasItem) and it.binding.role == 'empty':
            placeholder_item = it

    existing_rendered: VideoCanvasItem | None = None
    for it in reversed(snapshot.canvasItems):
        if it.id not in visible_ids or not isinstance(it, VideoCanvasItem):
            continue
        if getattr(it.binding, 'role', None) != 'material':
            continue
        mat_a = assets_by_id.get(it.binding.objectRef.assetId)
        if (
            mat_a is not None
            and mat_a.provenance.source == 'rendered'
            and mat_a.provenance.editorDocumentId == tl_doc.id
        ):
            existing_rendered = it
            break

    render_versions = [
        ObjectVersion(objectType='editor_document', id=tl_doc.id, revision=tl_doc.revision),
        *(
            ObjectVersion(objectType='canvas_item', id=item.id, revision=item.revision)
            for item in (tl_item, existing_rendered, placeholder_item)
            if item is not None
        ),
    ]

    base_drama_title = (discovered_wf_title or copy['default_drama_title']).strip()[:80]
    fc_suffix = 'Final Cut' if content_loc == 'en-US' else '成片'
    final_node_title = ((title or '').strip() or f'{base_drama_title} · {fc_suffix}')[:255]

    width = int(tl_doc.data.width)
    height = int(tl_doc.data.height)
    fps = int(tl_doc.data.fps)
    visual_track = next((tr for tr in tl_doc.data.tracks if tr.kind == 'visual'), None)
    if visual_track is None or not visual_track.clips:
        raise storyboard_error('storyboard_render_empty', locale)
    audio_tracks = [tr for tr in tl_doc.data.tracks if tr.kind == 'audio' and not tr.muted and tr.clips]
    expected_tl_dur = timeline_duration(tl_doc.data)
    total_expected_frames = max(1, int(round(expected_tl_dur * fps)))

    font_file: Path | None = None
    try:
        cand_font = default_timeline_font()
        if cand_font.is_file():
            font_file = cand_font
    except Exception:
        font_file = None

    subtitle_burned_count = 0

    try:
        with Workspace() as workspace:
            copied_assets: dict[UUID, Path] = {}

            def local_asset_file(asset_id: UUID) -> tuple[Any, Path]:
                asset_obj = assets_by_id.get(asset_id)
                if asset_obj is None:
                    raise storyboard_error('storyboard_source', locale)
                if asset_id not in copied_assets:
                    ext = Path(asset_obj.name).suffix or (
                        '.mp4' if asset_obj.kind == 'video' else '.png' if asset_obj.kind == 'image' else '.wav'
                    )
                    dest = workspace.path / f'src_{len(copied_assets):03d}{ext}'
                    service.assets.copy_input(snapshot, asset_obj, dest, for_publication=True)
                    copied_assets[asset_id] = dest
                return asset_obj, copied_assets[asset_id]

            overlay_pngs: list[tuple[TimelineTextOverlay, Path]] = []
            for ov_idx, ov in enumerate(tl_doc.data.overlays):
                ov_png = workspace.path / f'sub_{ov_idx:03d}.png'
                if render_subtitle_overlay_png(
                    ov_png,
                    width=width,
                    height=height,
                    overlay=ov,
                    font_path=font_file,
                ):
                    overlay_pngs.append((ov, ov_png))

            segment_paths: list[Path] = []
            v_cursor = 0.0
            emitted_frames = 0
            num_v_clips = len(visual_track.clips)

            for c_idx, cl in enumerate(visual_track.clips):
                win_start = v_cursor
                win_end = win_start + cl.duration()
                v_cursor = win_end
                if c_idx == num_v_clips - 1:
                    seg_frames = max(1, total_expected_frames - emitted_frames)
                else:
                    target_end_frame = int(round(win_end * fps))
                    seg_frames = max(1, target_end_frame - emitted_frames)
                emitted_frames += seg_frames
                seg_dur = seg_frames / float(fps)

                src_asset, src_path = local_asset_file(cl.resource.asset.assetId)
                overlapping_ovs: list[tuple[Path, float, float]] = []
                for ov, ov_png in overlay_pngs:
                    if ov.end > win_start + 1e-3 and ov.start < win_end - 1e-3:
                        rs = max(0.0, float(ov.start) - win_start)
                        re_t = min(seg_dur, float(ov.end) - win_start)
                        if re_t - rs >= 0.02:
                            overlapping_ovs.append((ov_png, rs, re_t))
                subtitle_burned_count += len(overlapping_ovs)

                part_out = workspace.path / f'part_{c_idx:04d}.mp4'
                base_v_filter = (
                    f'scale={width}:{height}:force_original_aspect_ratio=decrease,'
                    f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p'
                )
                args: list[str] = ['ffmpeg', '-nostdin', '-v', 'error', '-y']
                has_src_audio = False
                speed = float(cl.speed or 1.0)
                vol = float(cl.volume if cl.volume is not None else 1.0)
                clip_muted = bool(visual_track.muted or cl.muted or vol <= 1e-4)

                if src_asset.kind == 'image':
                    args += [
                        '-loop', '1',
                        '-framerate', str(fps),
                        '-t', f'{seg_dur:.6f}',
                        '-i', str(src_path),
                        '-f', 'lavfi',
                        '-t', f'{seg_dur:.6f}',
                        '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000',
                    ]
                    null_audio_idx = 1
                    sub_start_idx = 2
                else:
                    probe = video_info(src_path)
                    has_src_audio = bool(probe.get('hasAudio')) and not clip_muted
                    if float(cl.inPoint or 0.0) > 1e-4:
                        args += ['-ss', f'{float(cl.inPoint):.6f}']
                    args += ['-i', str(src_path)]
                    if abs(speed - 1.0) > 1e-3:
                        base_v_filter = f'setpts={1.0 / speed:.6f}*PTS,' + base_v_filter
                    if has_src_audio:
                        null_audio_idx = -1
                        sub_start_idx = 1
                    else:
                        args += [
                            '-f', 'lavfi',
                            '-t', f'{seg_dur:.6f}',
                            '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000',
                        ]
                        null_audio_idx = 1
                        sub_start_idx = 2

                for ov_png, _, _ in overlapping_ovs:
                    args += ['-i', str(ov_png)]

                fc_parts: list[str] = [f'[0:v]{base_v_filter}[v0]']
                cur_v_lbl = 'v0'
                for ov_i, (_, rs, re_t) in enumerate(overlapping_ovs):
                    in_idx = sub_start_idx + ov_i
                    nxt_lbl = f'v{ov_i + 1}'
                    fc_parts.append(
                        f"[{cur_v_lbl}][{in_idx}:v]overlay=0:0:enable='between(t,{rs:.3f},{re_t:.3f})'[{nxt_lbl}]"
                    )
                    cur_v_lbl = nxt_lbl
                if overlapping_ovs:
                    fc_parts.append(f'[{cur_v_lbl}]format=yuv420p[vout]')
                    final_v_lbl = 'vout'
                else:
                    final_v_lbl = cur_v_lbl

                if has_src_audio:
                    a_chain = 'aresample=48000,aformat=channel_layouts=stereo'
                    if abs(speed - 1.0) > 1e-3 and 0.5 <= speed <= 2.0:
                        a_chain = f'atempo={speed:.4f},' + a_chain
                    if abs(vol - 1.0) > 1e-3:
                        a_chain = f'volume={vol:.4f},' + a_chain
                    fc_parts.append(f'[0:a]{a_chain},apad=whole_dur={seg_dur:.6f}[aout]')
                    audio_map = '[aout]'
                else:
                    audio_map = f'{null_audio_idx}:a'

                args += [
                    '-filter_complex', ';'.join(fc_parts),
                    '-map', f'[{final_v_lbl}]',
                    '-map', audio_map,
                    '-frames:v', str(seg_frames),
                    '-r', str(fps),
                    '-t', f'{seg_dur:.6f}',
                    '-c:v', 'libx264',
                    '-preset', 'ultrafast',
                    '-crf', '20',
                    '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac',
                    '-ar', '48000',
                    '-ac', '2',
                    '-b:a', '192k',
                    '-movflags', '+faststart',
                    str(part_out),
                ]
                _ffmpeg_run(args, timeout=600)
                segment_paths.append(part_out)

            if len(segment_paths) == 1:
                joined_mp4 = segment_paths[0]
            else:
                joined_mp4 = workspace.path / 'joined.mp4'
                manifest = ''.join(f"file '{p.as_posix()}'\n" for p in segment_paths)
                list_file = workspace.write('concat.txt', manifest.encode('utf-8'))
                _ffmpeg_run(
                    [
                        'ffmpeg', '-nostdin', '-v', 'error', '-y',
                        '-f', 'concat', '-safe', '0', '-i', str(list_file),
                        '-c', 'copy', '-movflags', '+faststart', str(joined_mp4),
                    ],
                    timeout=600,
                )

            active_audio_entries: list[tuple[Path, float, float, float, float]] = []
            for atr in audio_tracks:
                for acl in atr.clips:
                    if acl.muted or float(acl.volume if acl.volume is not None else 1.0) <= 1e-4:
                        continue
                    _, a_path = local_asset_file(acl.resource.asset.assetId)
                    active_audio_entries.append(
                        (
                            a_path,
                            max(0.0, float(acl.start or 0.0)),
                            max(0.0, float(acl.inPoint or 0.0)),
                            max(0.04, float(acl.duration())),
                            float(acl.volume if acl.volume is not None else 1.0),
                        )
                    )

            if active_audio_entries:
                final_mp4 = workspace.path / 'final_cut.mp4'
                mix_args = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(joined_mp4)]
                mix_filters: list[str] = ['[0:a]aresample=48000,aformat=channel_layouts=stereo[a0]']
                mix_labels = ['[a0]']
                for a_i, (a_path, a_start, a_in, a_dur, a_vol) in enumerate(active_audio_entries, 1):
                    if a_in > 1e-4:
                        mix_args += ['-ss', f'{a_in:.6f}']
                    mix_args += ['-t', f'{a_dur:.6f}', '-i', str(a_path)]
                    delay_ms = max(0, int(round(a_start * 1000.0)))
                    lbl = f'a{a_i}'
                    vol_part = f',volume={a_vol:.4f}' if abs(a_vol - 1.0) > 1e-3 else ''
                    delay_part = f',adelay={delay_ms}|{delay_ms}' if delay_ms > 0 else ''
                    mix_filters.append(
                        f'[{a_i}:a]aresample=48000,aformat=channel_layouts=stereo{vol_part}{delay_part}[{lbl}]'
                    )
                    mix_labels.append(f'[{lbl}]')
                total_dur_s = emitted_frames / float(fps)
                mix_filters.append(
                    f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
                    f"apad=whole_dur={total_dur_s:.6f}[amixed]"
                )
                mix_args += [
                    '-filter_complex', ';'.join(mix_filters),
                    '-map', '0:v:0',
                    '-map', '[amixed]',
                    '-t', f'{total_dur_s:.6f}',
                    '-c:v', 'copy',
                    '-c:a', 'aac',
                    '-ar', '48000',
                    '-ac', '2',
                    '-b:a', '192k',
                    '-movflags', '+faststart',
                    str(final_mp4),
                ]
                _ffmpeg_run(mix_args, timeout=600)
            else:
                final_mp4 = joined_mp4

            mp4_filename = gateway().asset_name(f'{final_node_title}.mp4')
            upload_handle = uuid5(cmd_id, 'drama-final-cut-upload')
            import_cmd_id = uuid5(cmd_id, 'drama-final-cut-import')
            staged_asset_id = gateway().upload_asset_id(project_id, upload_handle)
            uploaded = service.assets.stage_output(project_id, upload_handle, mp4_filename, final_mp4, expected_kind='video')
            import_cmd = parse_command(
                dict(
                    commandId=import_cmd_id,
                    projectId=project_id,
                    type='asset.import',
                    expectedVersions=render_versions,
                    payload=dict(uploadHandle=upload_handle, name=mp4_filename, expectedKind='video'),
                )
            )
            import_receipt = service.assets.register(
                import_cmd,
                session=session,
                source=source,
                trusted_upload=True,
            )
            if import_receipt.status != 'applied':
                write = AssetFileWrite(
                    assetId=staged_asset_id, uploadHandle=upload_handle,
                    fingerprint=uploaded.fingerprint, size=uploaded.metadata.size,
                )
                service.projects.discard_uncommitted_files(project_id, (write,))
                issue = import_receipt.issues[0]
                raise ProjectError(issue.message, 409, code=issue.code)
    except ProjectError:
        raise
    except Exception as exc:
        raise storyboard_error('storyboard_render_failed', locale, reason=str(exc)[:240]) from exc

    registered_asset = service.assets.get(project_id, staged_asset_id)
    hero = existing_rendered or placeholder_item
    hero_w, hero_h = (248.0, 344.0) if eff_aspect in {'9:16', '3:4'} else (268.0, 180.0)
    if hero is not None:
        hero_w, hero_h = hero.width, hero.height
    hero_pos = hero.position if hero is not None else Point(
        x=round(tl_item.position.x + tl_item.width + 52.0, 1),
        y=round(tl_item.position.y + (tl_item.height - hero_h) / 2.0, 1),
    )
    output_item_id = existing_rendered.id if existing_rendered is not None else uuid5(cmd_id, 'drama-final-cut-output')
    pub_versions = [
        *render_versions,
        ObjectVersion(objectType='asset', id=registered_asset.id, revision=registered_asset.revision),
    ]
    pub_payload = TimelinePublishRender(
        itemId=tl_item.id,
        editorId=tl_doc.id,
        asset=asset_ref(registered_asset),
        outputId=output_item_id,
        expectedOutputRevision=(existing_rendered.revision if existing_rendered is not None else None),
        title=final_node_title,
        position=hero_pos,
    )
    pub_cmd = parse_command(
        dict(
            commandId=uuid5(cmd_id, 'drama-final-cut-publish'),
            projectId=project_id,
            type='timeline.publishRender',
            expectedVersions=pub_versions,
            payload=pub_payload,
        )
    )
    pub_receipt = service.canvas.execute(pub_cmd, session=session, source=source)
    if pub_receipt.status == 'rejected':
        issue = pub_receipt.issues[0]
        raise ProjectError(issue.message, 409, code=issue.code)

    last_cursor = pub_receipt.eventCursor
    discrepancies: list[dict] = []
    if existing_rendered is None:
        layout_versions = [
            v for v in pub_receipt.changed if v.objectType == 'canvas_item' and v.id == output_item_id
        ]
        layout_ops = [
            dict(type='canvas.update', payload=dict(itemId=output_item_id, width=hero_w, height=hero_h))
        ]
        if placeholder_item is not None and not placeholder_item.locked:
            layout_versions.append(ObjectVersion(
                objectType='canvas_item', id=placeholder_item.id, revision=placeholder_item.revision,
            ))
            layout_ops.append(dict(type='canvas.hide', payload=dict(itemId=placeholder_item.id)))
        layout_cmd = parse_command(
            dict(
                commandId=uuid5(cmd_id, 'drama-final-cut-hero-size'),
                projectId=project_id,
                type='creation.batch',
                expectedVersions=layout_versions,
                payload=dict(operations=layout_ops),
            )
        )
        layout_receipt = service.canvas.execute(layout_cmd, session=session, source=source)
        if layout_receipt.status == 'applied':
            last_cursor = layout_receipt.eventCursor
        elif layout_receipt.status == 'rejected':
            issue = layout_receipt.issues[0]
            discrepancies.append(dict(
                code=issue.code, targetId=str(output_item_id), expected='layout applied',
                actual=layout_receipt.status, message=issue.message,
            ))

    after_pub_snap = service.projects.snapshot(project_id)
    published_item = next((it for it in after_pub_snap.canvasItems if it.id == output_item_id), None)
    persisted_asset = next((a for a in after_pub_snap.assets if a.id == staged_asset_id), None)
    vis_after = visible_item_ids(after_pub_snap)
    if published_item is None or published_item.id not in vis_after:
        discrepancies.append(
            dict(
                code='final_cut_item_missing',
                targetId=str(output_item_id),
                expected='visible video item',
                actual='missing',
                message='Rendered final-cut video node was not visible on persisted readback.',
            )
        )
    elif getattr(published_item.binding, 'role', None) != 'material' or published_item.binding.objectRef.assetId != staged_asset_id:
        discrepancies.append(
            dict(
                code='final_cut_binding_mismatch',
                targetId=str(output_item_id),
                expected=str(staged_asset_id),
                actual=str(getattr(getattr(published_item.binding, 'objectRef', None), 'assetId', None)),
                message='Final-cut canvas node binding did not match rendered MP4 asset on readback.',
            )
        )
    provenance = persisted_asset.provenance if persisted_asset is not None else None
    if (
        provenance is None
        or provenance.source != 'rendered'
        or provenance.editorDocumentId != tl_doc.id
        or provenance.editorRevision != tl_doc.revision
    ):
        discrepancies.append(
            dict(
                code='final_cut_provenance_mismatch',
                targetId=str(staged_asset_id),
                expected=f'rendered:{tl_doc.id}@{tl_doc.revision}',
                actual=(
                    f'{provenance.source}:{provenance.editorDocumentId}@{provenance.editorRevision}'
                    if provenance else 'missing'
                ),
                message='Rendered MP4 asset provenance did not link back to the rough-cut timeline.',
            )
        )
    actual_dur = float(persisted_asset.metadata.durationSeconds or 0.0) if persisted_asset is not None else 0.0
    if abs(actual_dur - expected_tl_dur) > max(0.2, 2.0 / fps):
        discrepancies.append(
            dict(
                code='final_cut_duration_mismatch',
                targetId=str(staged_asset_id),
                expected=f'{expected_tl_dur:.3f}',
                actual=f'{actual_dur:.3f}',
                message='Rendered MP4 duration differed from persisted rough-cut timeline duration.',
            )
        )
    rb_passed = len(discrepancies) == 0
    rb_summary = (
        (
            f'Final cut readback verified: {len(visual_track.clips)} clip(s), {actual_dur:.1f}s MP4 bound to canvas node.'
            if content_loc == 'en-US'
            else f'成片回读核验通过：共 {len(visual_track.clips)} 段片段，{actual_dur:.1f}s MP4 已绑定至画布成片节点。'
        )
        if rb_passed
        else discrepancies[0]['message']
    )
    readback_report = dict(
        passed=rb_passed,
        stage='final_cut_render',
        checkedCounts=dict(
            visualClips=len(visual_track.clips),
            subtitleOverlaysBurned=subtitle_burned_count,
        ),
        discrepancies=discrepancies,
        summary=rb_summary,
    )

    return dict(
        status=pub_receipt.status,
        projectId=str(project_id),
        workflowId=target_wf,
        eventCursor=last_cursor,
        timelineItemId=str(tl_item.id),
        timelineEditorId=str(tl_doc.id),
        finalCutItemId=str(output_item_id),
        finalCutAssetId=str(staged_asset_id),
        title=final_node_title,
        aspectRatio=eff_aspect,
        width=width,
        height=height,
        fps=fps,
        durationSeconds=round(actual_dur, 3),
        visualClipCount=len(visual_track.clips),
        videoClipCount=int(sync_res.get('videoClipCount') or 0),
        animaticImageClipCount=int(sync_res.get('animaticImageClipCount') or 0),
        audioClipCount=int(sync_res.get('audioClipCount') or 0),
        subtitleBurnedCount=subtitle_burned_count,
        readbackVerification=readback_report,
        receipt=pub_receipt.model_dump(mode='json'),
    )
