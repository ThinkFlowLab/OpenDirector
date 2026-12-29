"""Thin authoritative application facade for the 4-stage Short Drama vertical slice."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator
from hashlib import sha256
import json
import re
from threading import Lock
from uuid import UUID, uuid4, uuid5

from opendirector.application.creation.creation_canvas import CreationCanvas, visible_item_ids
from opendirector.application.creation.drama_llm_harness import (
    AnchoredScriptPlan,
    extract_anchored_segments,
    rebreak_l3_segment,
    resolve_drama_llm_config,
    run_llm_storyboard_harness,
    stream_llm_storyboard_harness,
)
from opendirector.application.creation.drama_rule_draft_parser import (
    build_rule_draft_storyboard,
    extract_table_rows,
    find_shot_table_header,
    is_total_row,
    parse_duration_ms,
    split_entity_names,
    try_build_ten_column_storyboard,
)
from opendirector.application.creation.drama_timeline_projection import (
    render_drama_final_cut,
    sync_drama_timeline,
)
from opendirector.application.creation.drama_workflow_ops import (
    bind_workflow_models,
    expand_workflow_shots,
    parse_tag_map,
    unpack_workflow_clip,
)
from opendirector.application.library.creation_assets import CreationAssets
from opendirector.domain.creation.base import digest
from opendirector.domain.creation.commands import BatchPayload, CommandReceipt, parse_command
from opendirector.domain.creation.contract_messages import contract_text
from opendirector.domain.creation.drama_canvas_projector import (
    confirmed_storyboard,
    extract_placement_metadata,
    prepare_storyboard,
    storyboard_diff,
)
from opendirector.domain.creation.drama_clip_planner import extract_video_capability_profile
from opendirector.domain.creation.drama_diagnostics import (
    run_l5_gate_checklist,
    verify_draft_artifact_readback,
    verify_place_artifact_readback,
)
from opendirector.domain.creation.drama_registry import (
    DramaAspectRatio,
    DramaStyleSpec,
    StoryboardMode,
    StoryboardParseMode,
    compute_storyboard_blast_radius,
    infer_drama_locale,
)
from opendirector.domain.creation.drama_script import (
    Storyboard,
    StoryboardBreakdownMeta,
    StoryboardRevision,
    auto_optimize_storyboard_timing,
    check_storyboard_dialogue_timing,
    format_mm_ss,
    storyboard_error,
    with_derived_timecodes,
)
from opendirector.domain.creation.project import ProjectSnapshot
from opendirector.domain.creation.validation import BatchPreview, ContractError
from opendirector.domain.input_rules import input_rules
from opendirector.domain.projects import ProjectError
from opendirector.ports.gateway import gateway


class CreationStoryboardService:
    """Thin facade orchestrating Stage 1 (Registry), Stage 2 (Shot Script), Stage 3 (Clip Planner), and Stage 4 (Compiler & Canvas/Timeline Projection)."""

    def __init__(self, projects, configs=None, *, availability=None, llm_complete=None, llm_stream=None):
        self.projects = projects
        if configs is None and hasattr(projects, 'local') and hasattr(projects.local, 'repository'):
            self.configs = gateway().models(projects.local.repository)
        else:
            self.configs = configs
        self.availability = availability
        self._llm_complete = llm_complete
        self._llm_stream = llm_stream
        self.assets = CreationAssets(projects)
        self.canvas = CreationCanvas(projects)
        self._preview_cache: OrderedDict[tuple[str, str], dict] = OrderedDict()
        self._place_receipt_cache: dict[tuple[str, str], dict] = {}
        self._sync_receipt_cache: dict[tuple[str, str], dict] = {}
        self._rough_cut_ledger_cache: dict[tuple[str, str], dict] = {}
        self._cache_lock = Lock()
        self._sync_locks: dict[str, Lock] = {}
        state_root = getattr(projects, 'state_dir', None)
        if state_root is not None:
            self._state_dir = gateway().directory(gateway().child(state_root, 'storyboard-state'))
            self._state_dir.mkdir(parents=True, exist_ok=True)
        else:
            self._state_dir = None

    @staticmethod
    def _parse_tag_map(tags: tuple[str, ...]) -> dict[str, str]:
        return parse_tag_map(tags)

    def _resolve_model_config(self, config_id: UUID | str | None, kind: str) -> dict | None:
        if self.configs is None or config_id is None:
            return None
        target_id = str(config_id)
        try:
            return self.configs.resolve(target_id, kind)
        except (ProjectError, AttributeError):
            try:
                return next(
                    (dict(m) for m in self.configs.list() if str(m.get('id')) == target_id and m.get('kind') == kind),
                    None,
                )
            except Exception:
                return None

    def _live_availability_map(self) -> dict[str, tuple[str, str]]:
        if self.availability is None:
            return {}
        try:
            cat = self.availability.list()
            rows = cat.get('models') if isinstance(cat, dict) else getattr(cat, 'models', ())
            out: dict[str, tuple[str, str]] = {}
            for row in rows or ():
                if isinstance(row, dict):
                    cid = str(row.get('configId') or row.get('id') or '')
                    st = str(row.get('status') or '')
                    rc = str(row.get('reasonCode') or '')
                else:
                    cid = str(getattr(row, 'configId', '') or '')
                    st = str(getattr(row, 'status', '') or '')
                    rc = str(getattr(row, 'reasonCode', '') or '')
                if cid and st:
                    out[cid] = (st, rc)
            return out
        except Exception:
            return {}

    @staticmethod
    def _availability_health_tier(
        cand: dict | None,
        live_avail: dict[str, tuple[str, str]],
    ) -> int:
        if not cand:
            return 2
        cid = str(cand.get('id') or '')
        avail_obj = cand.get('availability')
        inline_st = avail_obj.get('status') if isinstance(avail_obj, dict) else None
        inline_rc = avail_obj.get('reasonCode') if isinstance(avail_obj, dict) else None
        live = live_avail.get(cid)
        eff_st = (live[0] if live else None) or inline_st
        eff_rc = (live[1] if live else None) or inline_rc or ''
        unavailable_reasons = {
            'connection_failed',
            'authentication_failed',
            'quota_exceeded',
            'access_denied',
            'endpoint_not_found',
        }
        if eff_st == 'unavailable' or eff_rc in unavailable_reasons:
            return 2
        if eff_st == 'available':
            return 0
        return 1

    @staticmethod
    def _extract_model_clip_bounds_sec(cand: dict) -> tuple[int, int]:
        profile = extract_video_capability_profile(input_rules(cand))
        return profile.minDurationMs // 1000, profile.maxDurationMs // 1000

    def _resolve_default_model_config(
        self,
        kind: str,
        preferred_id: UUID | None = None,
        *,
        snapshot: ProjectSnapshot | None = None,
    ) -> dict | None:
        non_gen_protocols = {
            'vllm_omni_segmentation',
            'vllm_omni_depth',
            'vllm_omni_bodies',
            'vllm_omni_asr',
            'vllm_omni_score',
            'vllm_omni_music',
        }
        live_avail = self._live_availability_map()
        candidates: list[dict] = []
        if self.configs is not None:
            try:
                candidates = [
                    dict(m)
                    for m in self.configs.list()
                    if m.get('kind') == kind and m.get('protocol') not in non_gen_protocols
                ]
            except Exception:
                candidates = []

        if preferred_id is not None:
            explicit = self._resolve_model_config(preferred_id, kind)
            if (
                explicit is not None
                and explicit.get('kind') == kind
                and explicit.get('protocol') not in non_gen_protocols
            ):
                return explicit

        if not candidates:
            return None

        candidates_by_id = {str(c.get('id') or ''): c for c in candidates if c.get('id')}
        non_harness_tiers = [
            self._availability_health_tier(c, live_avail)
            for c in candidates
            if c.get('connectionType') != 'harness'
        ]
        best_tier = min(non_harness_tiers) if non_harness_tiers else 2

        if snapshot is not None:
            specs_by_id = {s.id: s for s in getattr(snapshot, 'generationSpecs', ()) or ()}
            vis_ids = visible_item_ids(snapshot)
            for item in reversed(getattr(snapshot, 'canvasItems', ()) or ()):
                if item.id not in vis_ids or getattr(item.binding, 'role', None) != 'generation':
                    continue
                spec = specs_by_id.get(item.binding.objectRef.id)
                if spec is None or spec.kind != kind or spec.modelConfigId is None:
                    continue
                bound = candidates_by_id.get(str(spec.modelConfigId))
                if bound is not None and bound.get('connectionType') != 'harness':
                    bt = self._availability_health_tier(bound, live_avail)
                    if bt < 2 and bt <= best_tier:
                        return bound
            for spec in reversed(getattr(snapshot, 'generationSpecs', ()) or ()):
                if spec.kind != kind or spec.modelConfigId is None:
                    continue
                bound = candidates_by_id.get(str(spec.modelConfigId))
                if bound is not None and bound.get('connectionType') != 'harness':
                    bt = self._availability_health_tier(bound, live_avail)
                    if bt < 2 and bt <= best_tier:
                        return bound

        def _rank(idx_and_cand: tuple[int, dict]) -> tuple[int, int, int]:
            idx, cand = idx_and_cand
            is_harness = 1 if cand.get('connectionType') == 'harness' else 0
            health_tier = self._availability_health_tier(cand, live_avail)
            return (is_harness, health_tier, idx)

        return min(enumerate(candidates), key=_rank)[1]

    def _resolve_style_models(
        self,
        plan: Storyboard | None,
        *,
        snapshot: ProjectSnapshot | None = None,
    ) -> tuple[dict | None, dict | None, dict | None]:
        style = plan.style if (plan is not None and plan.style is not None) else None
        return (
            self._resolve_default_model_config('image', style.imageModelConfigId if style else None, snapshot=snapshot),
            self._resolve_default_model_config('video', style.videoModelConfigId if style else None, snapshot=snapshot),
            self._resolve_model_config(style.speechModelConfigId, 'audio') if style else None,
        )


    def _read_state_json(self, name: str) -> dict | None:
        if self._state_dir is None:
            return None
        target = gateway().child(self._state_dir, name)
        if not target.is_file():
            return None
        try:
            return gateway().read_json(target)
        except Exception:
            return None

    def _write_state_json(self, name: str, payload: dict) -> None:
        if self._state_dir is None:
            return
        target = gateway().child(self._state_dir, name)
        gateway().write_json(target, payload)
        gateway().sync_directory(self._state_dir)

    def _remember_preview(
        self,
        project_id: UUID,
        version: str,
        batch: BatchPreview,
        *,
        plan: Storyboard,
        mode: StoryboardMode,
        placement_extra: dict | None = None,
    ) -> None:
        key = (str(project_id), str(version))
        record = {
            'batch': batch.model_dump(mode='json'),
            'planDigest': digest(plan),
            'storyboard': plan.model_dump(mode='json') if mode != 'text_only' else None,
            'mode': mode,
            'placementExtra': placement_extra,
        }
        with self._cache_lock:
            self._preview_cache[key] = record
            self._preview_cache.move_to_end(key)
            while len(self._preview_cache) > 64:
                self._preview_cache.popitem(last=False)
        self._write_state_json(f'preview-{project_id}-{version}.json', record)

    def _preview_data(self, project_id: UUID, version: UUID) -> dict | None:
        key = (str(project_id), str(version))
        with self._cache_lock:
            record = self._preview_cache.get(key)
        if record is None:
            record = self._read_state_json(f'preview-{project_id}-{version}.json')
            if record is not None:
                with self._cache_lock:
                    self._preview_cache[key] = record
        return record

    def _lookup_preview_record(
        self, project_id: UUID, version: UUID
    ) -> tuple[BatchPreview, str | None, str | None, dict | None] | None:
        record = self._preview_data(project_id, version)
        if record is None:
            return None
        batch = BatchPreview.model_validate(record['batch'])
        return batch, record.get('planDigest'), record.get('mode'), record.get('placementExtra')

    def _lookup_preview(self, project_id: UUID, version: UUID) -> BatchPreview | None:
        found = self._lookup_preview_record(project_id, version)
        return found[0] if found is not None else None

    def _remember_place_receipt(self, project_id: UUID, cmd_id: UUID, req_fp: str, receipt: CommandReceipt, extra: dict) -> None:
        key = (str(project_id), str(cmd_id))
        record = {
            'requestFingerprint': req_fp,
            'receipt': receipt.model_dump(mode='json'),
            'extra': extra,
        }
        with self._cache_lock:
            self._place_receipt_cache[key] = record
        self._write_state_json(f'place-{project_id}-{cmd_id}.json', record)

    def _lookup_place_receipt(self, project_id: UUID, cmd_id: UUID) -> dict | None:
        key = (str(project_id), str(cmd_id))
        with self._cache_lock:
            rec = self._place_receipt_cache.get(key)
        if rec is not None:
            return rec
        rec = self._read_state_json(f'place-{project_id}-{cmd_id}.json')
        if rec is not None:
            with self._cache_lock:
                self._place_receipt_cache[key] = rec
        return rec

    def _remember_sync_receipt(self, project_id: UUID, cmd_id: UUID, req_fp: str, response: dict) -> None:
        key = (str(project_id), str(cmd_id))
        record = {'requestFingerprint': req_fp, 'response': response}
        with self._cache_lock:
            self._sync_receipt_cache[key] = record
        self._write_state_json(f'sync-{project_id}-{cmd_id}.json', record)

    def _lookup_sync_receipt(self, project_id: UUID, cmd_id: UUID) -> dict | None:
        key = (str(project_id), str(cmd_id))
        with self._cache_lock:
            rec = self._sync_receipt_cache.get(key)
        if rec is not None:
            return rec
        rec = self._read_state_json(f'sync-{project_id}-{cmd_id}.json')
        if rec is not None:
            with self._cache_lock:
                self._sync_receipt_cache[key] = rec
        return rec

    def _load_rough_cut_ledger(self, project_id: UUID, tl_doc_id: UUID) -> dict:
        key = (str(project_id), str(tl_doc_id))
        with self._cache_lock:
            rec = self._rough_cut_ledger_cache.get(key)
        if rec is None:
            rec = self._read_state_json(f'roughcut-{project_id}-{tl_doc_id}.json')
            if rec is not None:
                with self._cache_lock:
                    self._rough_cut_ledger_cache[key] = rec
        return rec or {'visualClips': {}, 'audioClips': {}, 'overlays': {}, 'screenOverlays': {}}

    def _save_rough_cut_ledger(self, project_id: UUID, tl_doc_id: UUID, ledger: dict) -> None:
        key = (str(project_id), str(tl_doc_id))
        with self._cache_lock:
            self._rough_cut_ledger_cache[key] = ledger
        self._write_state_json(f'roughcut-{project_id}-{tl_doc_id}.json', ledger)

    def _save_workflow_plan(self, project_id: UUID, workflow_id: str, plan: Storyboard) -> None:
        state_name = f'wfplan-{project_id}-{workflow_id}.json'
        prior = self._read_state_json(state_name) or {}
        unpacked_keys = list(prior.get('unpackedShotKeys') or ())
        payload: dict = {'workflowId': workflow_id, 'storyboard': plan.model_dump(mode='json')}
        if unpacked_keys:
            payload['unpackedShotKeys'] = unpacked_keys
        self._write_state_json(state_name, payload)

    def _load_workflow_plan(self, project_id: UUID, workflow_id: str | None) -> Storyboard | None:
        if not workflow_id:
            return None
        rec = self._read_state_json(f'wfplan-{project_id}-{workflow_id}.json')
        if not rec or not isinstance(rec.get('storyboard'), dict):
            return None
        try:
            return Storyboard.model_validate(rec['storyboard'])
        except Exception:
            return None

    def _load_unpacked_shot_keys(self, project_id: UUID, snapshot: ProjectSnapshot) -> set[str]:
        vis_ids = visible_item_ids(snapshot)
        out: set[str] = set()
        wfs: list[str] = []
        for it in snapshot.canvasItems:
            if it.id not in vis_ids:
                continue
            tm = parse_tag_map(it.tags)
            wf = tm.get('drama')
            if wf and wf not in wfs:
                wfs.append(wf)
            if tm.get('drama-packed') == '0' and tm.get('drama-shot'):
                pass
        for wf in wfs:
            rec = self._read_state_json(f'wfplan-{project_id}-{wf}.json')
            if isinstance(rec, dict):
                for sk in rec.get('unpackedShotKeys') or ():
                    if isinstance(sk, str) and sk.strip():
                        out.add(sk.strip())
        return out

    def _save_draft_plan(self, project_id: UUID, source_ids: list[UUID], plan: Storyboard) -> None:
        self._write_state_json(
            f'draft-{project_id}.json',
            {
                'projectId': str(project_id),
                'sourceAssetIds': [str(aid) for aid in source_ids],
                'storyboard': plan.model_dump(mode='json'),
            },
        )

    def _load_draft_plan(self, project_id: UUID) -> Storyboard | None:
        rec = self._read_state_json(f'draft-{project_id}.json')
        if not rec or not isinstance(rec.get('storyboard'), dict):
            return None
        try:
            return Storyboard.model_validate(rec['storyboard'])
        except Exception:
            return None

    def _project_sync_mem_lock(self, project_id: UUID) -> Lock:
        key = str(project_id)
        with self._cache_lock:
            lock = self._sync_locks.get(key)
            if lock is None:
                lock = self._sync_locks[key] = Lock()
            return lock


    def prepare_draft_context(
        self,
        project_id: UUID,
        *,
        asset_id: UUID | None = None,
        asset_ids: tuple[UUID, ...] = (),
        text: str | None = None,
        title: str | None = None,
        style: DramaStyleSpec | None = None,
        llm_model_config_id: UUID | None = None,
        parse_mode: StoryboardParseMode = 'auto',
        auto_optimize_timing: bool = False,
        adapt_target_to_natural_floor: bool = False,
        session: str | None = None,
        source: str = 'ui',
        operation_id: UUID | None = None,
        locale: str | None = None,
    ) -> dict:
        if parse_mode not in {'auto', 'llm', 'rule'}:
            raise storyboard_error('storyboard_input', locale)
        resolved_llm = resolve_drama_llm_config(
            self.configs,
            llm_model_config_id=llm_model_config_id,
            parse_mode=parse_mode,
            locale=locale,
            has_custom_completer=(self._llm_complete is not None or self._llm_stream is not None),
        )

        ordered_ids: list[UUID] = []
        for candidate in (*([asset_id] if asset_id is not None else []), *asset_ids):
            if candidate not in ordered_ids:
                ordered_ids.append(candidate)

        wrote_text_asset = False
        if not ordered_ids:
            cleaned_text = (text or '').strip()
            if not cleaned_text:
                raise storyboard_error('storyboard_script_empty', locale)
            inferred_loc = infer_drama_locale(title, cleaned_text[:1000], fallback=locale)
            default_doc_name = 'Short Drama Script' if inferred_loc == 'en-US' else '短剧剧本'
            doc_title = (title or default_doc_name).strip()[:80] or default_doc_name
            safe_filename = re.sub(r'[/\\\x00-\x1f]+', '_', doc_title).strip('. ') or 'script'
            if not safe_filename.lower().endswith(('.md', '.txt')):
                safe_filename += '.md'
            write_cmd = parse_command(
                dict(
                    commandId=operation_id or uuid4(),
                    projectId=project_id,
                    type='asset.writeText',
                    payload=dict(name=safe_filename, text=cleaned_text),
                )
            )
            receipt = self.assets.write_text(write_cmd, session=session, source=source)
            if receipt.status == 'rejected':
                issue = receipt.issues[0]
                raise ProjectError(issue.message, 409, code=issue.code)
            created_asset = next((v.id for v in receipt.changed if v.objectType == 'asset'), None)
            if created_asset is None:
                snapshot_now = self.projects.snapshot(project_id)
                created_asset = snapshot_now.assets[-1].id
            ordered_ids.append(created_asset)
            wrote_text_asset = True

        snapshot = self.projects.snapshot(project_id)
        asset_map = {a.id: a for a in snapshot.assets if a.kind in {'file', 'text'}}
        if not set(ordered_ids) <= asset_map.keys():
            raise storyboard_error('storyboard_source', locale)

        documents = [
            (aid, asset_map[aid].name, self.assets.read_text(project_id, aid))
            for aid in ordered_ids
        ]
        raw_style = style or DramaStyleSpec(stylePreset='none')
        vid_cfg = self._resolve_default_model_config('video', raw_style.videoModelConfigId, snapshot=snapshot)
        img_cfg = self._resolve_default_model_config('image', raw_style.imageModelConfigId, snapshot=snapshot)
        profile = extract_video_capability_profile(
            input_rules(vid_cfg) if vid_cfg else None,
            input_rules(img_cfg) if img_cfg else None,
            style_min_ms=raw_style.minClipDurationMs if 'minClipDurationMs' in raw_style.model_fields_set else None,
            style_max_ms=raw_style.maxClipDurationMs if 'maxClipDurationMs' in raw_style.model_fields_set else None,
            style_max_refs=raw_style.maxReferenceImages,
        )
        effective_style = raw_style.model_copy(
            update={
                'minClipDurationMs': profile.minDurationMs,
                'maxClipDurationMs': profile.maxDurationMs,
                'maxReferenceImages': profile.maxReferenceImages,
            }
        )
        ten_col_storyboard = try_build_ten_column_storyboard(
            documents,
            explicit_title=title,
            style=effective_style,
            locale=locale,
        )
        anchored_plan: AnchoredScriptPlan = extract_anchored_segments(
            documents,
            explicit_title=title,
            locale=locale,
            extract_table_rows_fn=extract_table_rows,
            find_shot_table_header_fn=find_shot_table_header,
            split_names_fn=split_entity_names,
            is_total_row_fn=is_total_row,
            parse_duration_ms_fn=parse_duration_ms,
        )
        return {
            'projectId': project_id,
            'orderedIds': ordered_ids,
            'documents': documents,
            'title': title,
            'effectiveStyle': effective_style,
            'resolvedLlm': resolved_llm,
            'parseMode': parse_mode,
            'locale': locale,
            'anchoredPlan': anchored_plan,
            'tenColumnStoryboard': ten_col_storyboard,
            'wroteTextAsset': wrote_text_asset,
            'autoOptimizeTiming': auto_optimize_timing,
            'adaptTargetToNaturalFloor': adapt_target_to_natural_floor,
        }

    def _finalize_draft_response(
        self,
        project_id: UUID,
        *,
        ordered_ids: list[UUID],
        storyboard: Storyboard,
        breakdown_meta: StoryboardBreakdownMeta,
        effective_style: DramaStyleSpec,
        auto_optimize_timing: bool,
        adapt_target_to_natural_floor: bool,
        is_ten_column: bool,
        locale: str | None,
    ) -> dict:
        timing_opt_summary: dict | None = None
        if auto_optimize_timing and not is_ten_column:
            storyboard, timing_opt_summary = auto_optimize_storyboard_timing(
                storyboard,
                max_clip_duration_ms=effective_style.maxClipDurationMs,
                adapt_target_to_natural_floor=adapt_target_to_natural_floor,
            )
        storyboard = with_derived_timecodes(storyboard)
        ui_loc_final = infer_drama_locale(storyboard.title, storyboard.overview, fallback=locale)
        self._save_draft_plan(project_id, ordered_ids, storyboard)
        persisted_draft = self._load_draft_plan(project_id)
        snap_now = self.projects.snapshot(project_id)
        draft_readback = verify_draft_artifact_readback(
            storyboard,
            persisted_draft,
            snap_now,
            expected_source_asset_ids=ordered_ids,
            locale=ui_loc_final,
        )
        warnings = check_storyboard_dialogue_timing(storyboard)
        l5_final = run_l5_gate_checklist(storyboard, snapshot=snap_now, locale=ui_loc_final)
        blast_final = compute_storyboard_blast_radius(storyboard, snap_now)
        honest_verified = bool(
            breakdown_meta.harnessValidated
            and draft_readback.passed
            and l5_final.passed
            and l5_final.missingDialogueCount == 0
            and not any(
                it.code in {'l4_missing_first_frame', 'l4_missing_action_landing'}
                for it in l5_final.items
            )
        )
        if breakdown_meta.harnessValidated != honest_verified:
            breakdown_meta = breakdown_meta.model_copy(update={'harnessValidated': honest_verified})
        total_ms_final = sum(sh.durationMs for sc in storyboard.scenes for sh in sc.shots)
        resp = dict(
            projectId=str(project_id),
            sourceAssetId=str(ordered_ids[0]),
            sourceAssetIds=[str(aid) for aid in ordered_ids],
            storyboard=storyboard.model_dump(mode='json'),
            totalDurationMs=total_ms_final,
            formattedDuration=format_mm_ss(total_ms_final),
            timingWarnings=warnings,
            l5Checklist=l5_final.model_dump(mode='json'),
            readbackVerification=draft_readback.model_dump(mode='json'),
            blastRadius=blast_final.model_dump(mode='json'),
            breakdownMeta=breakdown_meta.model_dump(mode='json'),
        )
        if timing_opt_summary is not None:
            resp['timingOptimization'] = timing_opt_summary
        return resp

    async def stream_prepared_draft(self, ctx: dict) -> AsyncIterator[dict]:
        project_id: UUID = ctx['projectId']
        ordered_ids: list[UUID] = ctx['orderedIds']
        documents = ctx['documents']
        title: str | None = ctx['title']
        effective_style: DramaStyleSpec = ctx['effectiveStyle']
        resolved_llm: dict | None = ctx['resolvedLlm']
        parse_mode: StoryboardParseMode = ctx['parseMode']
        locale: str | None = ctx['locale']
        anchored_plan: AnchoredScriptPlan = ctx['anchoredPlan']

        total_chars = sum(len(seg.text) for seg in anchored_plan.segments)
        effective_engine = 'llm' if (resolved_llm is not None and parse_mode in {'auto', 'llm'}) else 'rule'
        model_name = (
            str(resolved_llm.get('modelId') or resolved_llm.get('name') or 'LLM')
            if effective_engine == 'llm' and resolved_llm is not None
            else None
        )
        yield {
            'type': 'anchoring_done',
            'parseMode': effective_engine,
            'modelName': model_name,
            'inputMode': anchored_plan.input_mode,
            'totalSegments': len(anchored_plan.segments),
            'charCount': total_chars,
            'segments': [
                {
                    'id': seg.segment_id,
                    'locator': seg.locator,
                    'kind': seg.kind,
                    'preview': seg.text[:140],
                }
                for seg in anchored_plan.segments
            ],
        }

        def build_rule_plan() -> Storyboard:
            return build_rule_draft_storyboard(
                documents,
                explicit_title=title,
                style=effective_style,
                locale=locale,
            )

        storyboard: Storyboard | None = None
        breakdown_meta: StoryboardBreakdownMeta | None = None
        ten_col_sb: Storyboard | None = ctx.get('tenColumnStoryboard')

        if ten_col_sb is not None:
            storyboard = ten_col_sb
            ui_loc = infer_drama_locale(storyboard.title, storyboard.overview, fallback=locale)
            yield {
                'type': 'l2_assets_ready',
                'attempt': 1,
                'assets': [{'key': a.key, 'kind': a.kind, 'name': a.name} for a in storyboard.assets],
            }
            yield {
                'type': 'l3_segments_ready',
                'attempt': 1,
                'segments': [
                    {'id': s.id, 'sceneId': s.sceneId, 'function': s.function, 'event': s.event, 'budgetSec': s.budgetSec}
                    for s in storyboard.l3Segments
                ],
            }
            all_10col_shots = [sh for sc in storyboard.scenes for sh in sc.shots]
            yield {
                'type': 'l4_segment_progress',
                'attempt': 1,
                'completedSegments': len(storyboard.l3Segments),
                'totalL3Segments': len(storyboard.l3Segments),
                'currentSegmentId': storyboard.l3Segments[-1].id if storyboard.l3Segments else None,
                'shotsReady': len(all_10col_shots),
            }
            l5_gate_10col = run_l5_gate_checklist(storyboard, locale=ui_loc)
            yield {
                'type': 'verifying',
                'attempt': 1,
                'verified': True,
                'receivedChars': total_chars,
                'receivedTokens': 0,
                'assetsClosed': len(storyboard.assets),
                'shotsCount': len(all_10col_shots),
                'locatorsMapped': sum(len(sh.sources) for sh in all_10col_shots),
                'timingWarningsCount': len(check_storyboard_dialogue_timing(storyboard)),
            }
            yield {
                'type': 'l5_gate_report',
                'l5Checklist': l5_gate_10col.model_dump(mode='json'),
            }
            breakdown_meta = StoryboardBreakdownMeta(
                engine='rule',
                modelName=None,
                harnessValidated=True,
                repairAttempts=0,
                notes=(
                    ('已识别 10 列导演分镜总表，完成无损直通映射与 L5 三轮校验。',)
                    if ui_loc == 'zh-CN'
                    else ('Detected 10-column director storyboard table; mapped losslessly with L5 3-pass verification.',)
                ),
            )
        elif resolved_llm is not None and parse_mode in {'auto', 'llm'}:
            async for ev in stream_llm_storyboard_harness(
                anchored_plan,
                config=resolved_llm,
                explicit_title=title,
                style=effective_style,
                parse_mode=parse_mode,
                locale=locale,
                rule_fallback_fn=build_rule_plan,
                llm_stream=self._llm_stream,
                llm_complete=self._llm_complete,
            ):
                if ev.get('type') == '_harness_done':
                    storyboard = ev['storyboard']
                    breakdown_meta = ev['breakdownMeta']
                else:
                    yield ev
        else:
            storyboard = await asyncio.to_thread(build_rule_plan)
            ui_loc = infer_drama_locale(storyboard.title, storyboard.overview, fallback=locale)
            rule_notes: tuple[str, ...] = ()
            if parse_mode == 'auto':
                rule_notes = (
                    ('当前未配置可用的对话/文本大模型，已使用确定性规则拆镜。',)
                    if ui_loc == 'zh-CN'
                    else ('No configured chat/text language model was found; used deterministic rule breakdown.',)
                )
            all_rule_shots = [sh for sc in storyboard.scenes for sh in sc.shots]
            l5_gate_rule = run_l5_gate_checklist(storyboard, locale=ui_loc)
            yield {
                'type': 'verifying',
                'attempt': 1,
                'verified': True,
                'receivedChars': total_chars,
                'receivedTokens': 0,
                'assetsClosed': len(storyboard.assets),
                'shotsCount': len(all_rule_shots),
                'locatorsMapped': sum(len(sh.sources) for sh in all_rule_shots),
                'timingWarningsCount': len(check_storyboard_dialogue_timing(storyboard)),
            }
            yield {
                'type': 'l5_gate_report',
                'l5Checklist': l5_gate_rule.model_dump(mode='json'),
            }
            breakdown_meta = StoryboardBreakdownMeta(
                engine='rule',
                modelName=None,
                harnessValidated=True,
                repairAttempts=0,
                notes=rule_notes,
            )

        assert storyboard is not None and breakdown_meta is not None
        stream_resp = self._finalize_draft_response(
            project_id,
            ordered_ids=ordered_ids,
            storyboard=storyboard,
            breakdown_meta=breakdown_meta,
            effective_style=effective_style,
            auto_optimize_timing=bool(ctx.get('autoOptimizeTiming')),
            adapt_target_to_natural_floor=bool(ctx.get('adaptTargetToNaturalFloor')),
            is_ten_column=(ten_col_sb is not None),
            locale=locale,
        )
        yield {
            'type': 'complete',
            'response': stream_resp,
        }

    def draft_from_script(
        self,
        project_id: UUID,
        *,
        asset_id: UUID | None = None,
        asset_ids: tuple[UUID, ...] = (),
        text: str | None = None,
        title: str | None = None,
        style: DramaStyleSpec | None = None,
        llm_model_config_id: UUID | None = None,
        parse_mode: StoryboardParseMode = 'auto',
        auto_optimize_timing: bool = False,
        adapt_target_to_natural_floor: bool = False,
        session: str | None = None,
        source: str = 'ui',
        operation_id: UUID | None = None,
        locale: str | None = None,
    ) -> dict:
        ctx = self.prepare_draft_context(
            project_id,
            asset_id=asset_id,
            asset_ids=asset_ids,
            text=text,
            title=title,
            style=style,
            llm_model_config_id=llm_model_config_id,
            parse_mode=parse_mode,
            auto_optimize_timing=auto_optimize_timing,
            adapt_target_to_natural_floor=adapt_target_to_natural_floor,
            session=session,
            source=source,
            operation_id=operation_id,
            locale=locale,
        )
        ordered_ids: list[UUID] = ctx['orderedIds']
        documents = ctx['documents']
        effective_style: DramaStyleSpec = ctx['effectiveStyle']
        resolved_llm: dict | None = ctx['resolvedLlm']
        anchored_plan: AnchoredScriptPlan = ctx['anchoredPlan']
        ten_col_sb: Storyboard | None = ctx.get('tenColumnStoryboard')

        def build_rule_plan() -> Storyboard:
            return build_rule_draft_storyboard(
                documents,
                explicit_title=title,
                style=effective_style,
                locale=locale,
            )

        if ten_col_sb is not None:
            storyboard = ten_col_sb
            ui_loc = infer_drama_locale(storyboard.title, storyboard.overview, fallback=locale)
            breakdown_meta = StoryboardBreakdownMeta(
                engine='rule',
                modelName=None,
                harnessValidated=True,
                repairAttempts=0,
                notes=(
                    ('已识别 10 列导演分镜总表，完成无损直通映射与 L5 三轮校验。',)
                    if ui_loc == 'zh-CN'
                    else ('Detected 10-column director storyboard table; mapped losslessly with L5 3-pass verification.',)
                ),
            )
        elif resolved_llm is not None and parse_mode in {'auto', 'llm'}:
            storyboard, breakdown_meta = run_llm_storyboard_harness(
                anchored_plan,
                config=resolved_llm,
                explicit_title=title,
                style=effective_style,
                parse_mode=parse_mode,
                locale=locale,
                rule_fallback_fn=build_rule_plan,
                llm_complete=self._llm_complete,
            )
        else:
            storyboard = build_rule_plan()
            ui_loc = infer_drama_locale(storyboard.title, storyboard.overview, fallback=locale)
            rule_notes: tuple[str, ...] = ()
            if parse_mode == 'auto':
                rule_notes = (
                    ('当前未配置可用的对话/文本大模型，已使用确定性规则拆镜。',)
                    if ui_loc == 'zh-CN'
                    else ('No configured chat/text language model was found; used deterministic rule breakdown.',)
                )
            breakdown_meta = StoryboardBreakdownMeta(
                engine='rule',
                modelName=None,
                harnessValidated=True,
                repairAttempts=0,
                notes=rule_notes,
            )

        return self._finalize_draft_response(
            project_id,
            ordered_ids=ordered_ids,
            storyboard=storyboard,
            breakdown_meta=breakdown_meta,
            effective_style=effective_style,
            auto_optimize_timing=auto_optimize_timing,
            adapt_target_to_natural_floor=adapt_target_to_natural_floor,
            is_ten_column=(ten_col_sb is not None),
            locale=locale,
        )

    def rebreak_segment(
        self,
        project_id: UUID,
        *,
        storyboard: Storyboard,
        segment_id: str,
        llm_model_config_id: UUID | None = None,
        parse_mode: StoryboardParseMode = 'auto',
        director_note: str | None = None,
        locale: str | None = None,
    ) -> dict:
        resolved_llm = resolve_drama_llm_config(
            self.configs,
            llm_model_config_id=llm_model_config_id,
            parse_mode=parse_mode,
            locale=locale,
            has_custom_completer=(self._llm_complete is not None),
        )
        updated_sb, meta = rebreak_l3_segment(
            storyboard,
            segment_id,
            config=resolved_llm,
            parse_mode=parse_mode,
            director_note=director_note,
            locale=locale,
            llm_complete=self._llm_complete,
        )
        ui_loc = infer_drama_locale(updated_sb.title, updated_sb.overview, fallback=locale)
        self._save_draft_plan(project_id, [], updated_sb)
        persisted_rebroken = self._load_draft_plan(project_id)
        snap = self.projects.snapshot(project_id)
        rebreak_readback = verify_draft_artifact_readback(
            updated_sb,
            persisted_rebroken,
            snap,
            locale=ui_loc,
        )
        warnings = check_storyboard_dialogue_timing(updated_sb)
        l5_gate = run_l5_gate_checklist(updated_sb, snapshot=snap, locale=ui_loc)
        blast = compute_storyboard_blast_radius(updated_sb, snap)
        total_ms = sum(sh.durationMs for sc in updated_sb.scenes for sh in sc.shots)
        return dict(
            projectId=str(project_id),
            segmentId=segment_id,
            storyboard=updated_sb.model_dump(mode='json'),
            totalDurationMs=total_ms,
            formattedDuration=format_mm_ss(total_ms),
            timingWarnings=warnings,
            l5Checklist=l5_gate.model_dump(mode='json'),
            readbackVerification=rebreak_readback.model_dump(mode='json'),
            blastRadius=blast.model_dump(mode='json'),
            breakdownMeta=meta.model_dump(mode='json'),
        )


    def preview_storyboard(
        self,
        project_id: UUID,
        plan: Storyboard,
        *,
        shot: int | None = None,
        mode: StoryboardMode = 'text_only',
        include_draft: bool = False,
        locale: str | None = None,
    ) -> tuple[BatchPreview, dict]:
        snapshot = self.projects.snapshot(project_id)
        img_cfg, vid_cfg, aud_cfg = self._resolve_style_models(plan, snapshot=snapshot)
        unpacked_keys = self._load_unpacked_shot_keys(project_id, snapshot)
        batch, result = prepare_storyboard(
            snapshot,
            plan,
            shot,
            mode=mode,
            image_model_config=img_cfg,
            video_model_config=vid_cfg,
            speech_model_config=aud_cfg,
            unpacked_shot_keys=unpacked_keys,
            locale=locale,
        )
        if shot is None:
            placement_extra = (
                {
                    'mode': mode,
                    'workflowId': result.get('workflowId'),
                    'assetPlacements': result.get('assets', []),
                    'shotPlacements': result.get('shots', []),
                    'clipPlans': result.get('clipPlans', []),
                    'anchorReconciliation': result.get('anchorReconciliation'),
                }
                if mode in {'workbench_workflow', 'progressive_workflow'}
                else {'mode': 'text_only'}
            )
            self._remember_preview(
                project_id,
                result['version'],
                batch,
                plan=plan,
                mode=mode,
                placement_extra=placement_extra,
            )
        if include_draft and shot is None:
            result = {**result, 'draft': batch.model_dump(mode='json')}
        return batch, result

    @staticmethod
    def _place_request_fingerprint(
        confirmed_version: UUID,
        mode: StoryboardMode,
        storyboard: Storyboard | None,
        draft: BatchPreview | dict | str | None,
    ) -> str:
        draft_fp: str | None = None
        if draft is not None:
            raw_str = (
                draft
                if isinstance(draft, str)
                else draft.model_dump_json()
                if isinstance(draft, BatchPreview)
                else json.dumps(draft, sort_keys=True, ensure_ascii=False)
            )
            draft_fp = sha256(raw_str.encode('utf-8')).hexdigest()
        payload = {
            'confirmedVersion': str(confirmed_version),
            'mode': mode,
            'storyboardDigest': digest(storyboard) if storyboard is not None else None,
            'draftFingerprint': draft_fp,
        }
        return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()

    def resolve_confirmed_batch(
        self,
        project_id: UUID,
        *,
        confirmed_version: UUID,
        mode: StoryboardMode = 'text_only',
        storyboard: Storyboard | None = None,
        draft: BatchPreview | dict | str | None = None,
        locale: str | None = None,
    ) -> tuple[BatchPayload, str, dict]:
        if draft is not None:
            raw = (
                draft
                if isinstance(draft, str)
                else draft.model_dump_json()
                if isinstance(draft, BatchPreview)
                else json.dumps(draft, ensure_ascii=False)
            )
            batch_obj = BatchPreview.model_validate_json(raw)
            payload, fingerprint = confirmed_storyboard(raw, confirmed_version)
            det_meta = extract_placement_metadata(payload)
            if det_meta.get('mode') != mode:
                raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
            if storyboard is not None:
                snap_at_draft = self.projects.snapshot(project_id).model_copy(
                    update={'eventCursor': batch_obj.eventCursor}
                )
                img_cfg, vid_cfg, aud_cfg = self._resolve_style_models(storyboard, snapshot=snap_at_draft)
                unpacked_keys = self._load_unpacked_shot_keys(project_id, snap_at_draft)
                recomputed, recomputed_preview = prepare_storyboard(
                    snap_at_draft,
                    storyboard,
                    mode=mode,
                    image_model_config=img_cfg,
                    video_model_config=vid_cfg,
                    speech_model_config=aud_cfg,
                    unpacked_shot_keys=unpacked_keys,
                    locale=locale,
                )
                if uuid5(recomputed.projectId, digest(recomputed)) != confirmed_version:
                    raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
                if mode in {'workbench_workflow', 'progressive_workflow'}:
                    det_meta = {
                        'mode': mode,
                        'workflowId': recomputed_preview.get('workflowId'),
                        'assetPlacements': recomputed_preview.get('assets', []),
                        'shotPlacements': recomputed_preview.get('shots', []),
                        'clipPlans': recomputed_preview.get('clipPlans', []),
                        'anchorReconciliation': recomputed_preview.get('anchorReconciliation'),
                    }
            return payload, fingerprint, det_meta

        cached_record = self._lookup_preview_record(project_id, confirmed_version)
        if cached_record is not None:
            cached_batch, cached_plan_digest, cached_mode, cached_extra = cached_record
            if cached_mode is not None and cached_mode != mode:
                raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
            if storyboard is not None and cached_plan_digest is not None and digest(storyboard) != cached_plan_digest:
                raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
            payload, fingerprint = confirmed_storyboard(cached_batch.model_dump_json(), confirmed_version)
            return payload, fingerprint, (dict(cached_extra) if cached_extra else extract_placement_metadata(payload))

        if storyboard is None:
            raise storyboard_error('storyboard_draft')

        snapshot = self.projects.snapshot(project_id)
        img_cfg, vid_cfg, aud_cfg = self._resolve_style_models(storyboard, snapshot=snapshot)
        unpacked_keys = self._load_unpacked_shot_keys(project_id, snapshot)
        batch, recomputed_preview = prepare_storyboard(
            snapshot,
            storyboard,
            mode=mode,
            image_model_config=img_cfg,
            video_model_config=vid_cfg,
            speech_model_config=aud_cfg,
            unpacked_shot_keys=unpacked_keys,
            locale=locale,
        )
        fingerprint = digest(batch)
        if uuid5(batch.projectId, fingerprint) != confirmed_version:
            raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
        payload, fingerprint = confirmed_storyboard(batch.model_dump_json(), confirmed_version)
        recomputed_extra = (
            {
                'mode': mode,
                'workflowId': recomputed_preview.get('workflowId'),
                'assetPlacements': recomputed_preview.get('assets', []),
                'shotPlacements': recomputed_preview.get('shots', []),
                'clipPlans': recomputed_preview.get('clipPlans', []),
                'anchorReconciliation': recomputed_preview.get('anchorReconciliation'),
            }
            if mode in {'workbench_workflow', 'progressive_workflow'}
            else {'mode': 'text_only'}
        )
        return payload, fingerprint, recomputed_extra

    def _confirmed_plan(self, project_id, version, mode, storyboard):
        if storyboard is not None or mode == 'text_only':
            return storyboard
        record = self._preview_data(project_id, version)
        if not record or not record.get('storyboard') or record['mode'] != mode:
            return None
        plan = Storyboard.model_validate(record['storyboard'])
        if digest(plan) != record['planDigest']:
            raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
        return plan

    def build_place_command(
        self,
        project_id: UUID,
        *,
        confirmed_version: UUID,
        mode: StoryboardMode = 'text_only',
        storyboard: Storyboard | None = None,
        draft: BatchPreview | dict | str | None = None,
        operation_id: UUID | None = None,
        locale: str | None = None,
    ):
        cmd_id = operation_id or confirmed_version
        verified_plan = self._confirmed_plan(project_id, confirmed_version, mode, storyboard)
        if mode != 'text_only' and verified_plan is not None:
            l5_precheck = run_l5_gate_checklist(verified_plan, locale=locale or 'zh-CN')
            if any(it.code == 'l2_unregistered_asset_ref' for it in l5_precheck.items):
                raise storyboard_error('storyboard_asset_reference', locale)
        req_fp = self._place_request_fingerprint(confirmed_version, mode, storyboard, draft)
        stored = self._lookup_place_receipt(project_id, cmd_id)
        if stored is not None and stored.get('requestFingerprint') != req_fp:
            raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict')

        payload, fingerprint, meta = self.resolve_confirmed_batch(
            project_id,
            confirmed_version=confirmed_version,
            mode=mode,
            storyboard=storyboard,
            draft=draft,
            locale=locale,
        )
        command = parse_command(
            dict(
                commandId=cmd_id,
                projectId=project_id,
                type='creation.batch',
                expectedPreview=fingerprint,
                expectedVersions=[],
                payload=payload.model_dump(mode='json'),
            )
        )
        return command, meta

    def place_storyboard(
        self,
        project_id: UUID,
        *,
        confirmed_version: UUID,
        mode: StoryboardMode = 'text_only',
        storyboard: Storyboard | None = None,
        draft: BatchPreview | dict | str | None = None,
        session: str | None = None,
        source: str = 'ui',
        operation_id: UUID | None = None,
        locale: str | None = None,
    ) -> tuple[CommandReceipt, dict]:
        cmd_id = operation_id or confirmed_version
        req_fp = self._place_request_fingerprint(confirmed_version, mode, storyboard, draft)
        stored = self._lookup_place_receipt(project_id, cmd_id)
        if stored is not None:
            if stored.get('requestFingerprint') != req_fp:
                raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict')
            return CommandReceipt.model_validate(stored['receipt']), dict(stored['extra'])

        try:
            existing_receipt = self.projects.receipt(project_id, cmd_id)
        except ProjectError:
            existing_receipt = None
        if existing_receipt is not None and existing_receipt.status == 'applied':
            try:
                command_check, meta_check = self.build_place_command(
                    project_id,
                    confirmed_version=confirmed_version,
                    mode=mode,
                    storyboard=storyboard,
                    draft=draft,
                    operation_id=cmd_id,
                    locale=locale,
                )
            except ContractError as err:
                if err.issue.code == 'preview_expired':
                    raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict') from err
                raise
            replayed = self.projects.replay(command_check)
            if replayed is None:
                raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict')
            return self.finish_placement(
                command_check, replayed, meta_check, confirmed_version, mode, storyboard, draft=draft, locale=locale
            )

        try:
            command, meta = self.build_place_command(
                project_id,
                confirmed_version=confirmed_version,
                mode=mode,
                storyboard=storyboard,
                draft=draft,
                operation_id=cmd_id,
                locale=locale,
            )
        except ContractError as error:
            if error.issue.code == 'preview_expired':
                if source in {'ui', 'agent'}:
                    self.projects.verify_session(project_id, session)
                snapshot = self.projects.snapshot(project_id)
                receipt = CommandReceipt(
                    commandId=cmd_id,
                    projectId=project_id,
                    inputFingerprint=req_fp,
                    status='rejected',
                    eventCursor=snapshot.eventCursor,
                    issues=(error.issue,),
                )
                return receipt, {'mode': mode}
            raise

        receipt = self.projects.execute(command, session=session, source=source)
        return self.finish_placement(
            command, receipt, meta, confirmed_version, mode, storyboard, draft=draft, locale=locale
        )

    def finish_placement(
        self, command, receipt: CommandReceipt, meta: dict, confirmed_version: UUID, mode: StoryboardMode,
        storyboard: Storyboard | None, *, draft=None, locale: str | None = None,
    ) -> tuple[CommandReceipt, dict]:
        project_id, cmd_id = command.projectId, command.commandId
        req_fp = self._place_request_fingerprint(confirmed_version, mode, storyboard, draft)
        stored = self._lookup_place_receipt(project_id, cmd_id)
        if stored is not None:
            if stored['requestFingerprint'] != req_fp:
                raise ProjectError(contract_text('command_conflict'), 409, code='command_conflict')
            return CommandReceipt.model_validate(stored['receipt']), dict(stored['extra'])
        storyboard = self._confirmed_plan(project_id, confirmed_version, mode, storyboard)
        extra: dict = dict(meta) if (meta and mode in {'workbench_workflow', 'progressive_workflow'}) else {'mode': mode}
        if receipt.status == 'applied':
            if mode in {'workbench_workflow', 'progressive_workflow'}:
                extra['idsFrozen'] = True
            persisted_snap = self.projects.snapshot(project_id)
            place_loc = (
                infer_drama_locale(storyboard.title, storyboard.overview, fallback=locale)
                if storyboard is not None
                else ('en-US' if (locale or '').lower().startswith('en') else 'zh-CN')
            )
            created_canvas_ids = [
                str(op.payload.item.id)
                for op in command.payload.operations
                if op.type in {'canvas.show', 'canvas.createGeneration'}
            ]
            extra['placedItemIds'] = created_canvas_ids
            place_readback = verify_place_artifact_readback(
                persisted_snap,
                expected_meta=extra,
                mode=mode,
                expected_item_ids=created_canvas_ids,
                locale=place_loc,
            )
            extra['readbackVerification'] = place_readback.model_dump(mode='json')
            if storyboard is not None and extra.get('workflowId'):
                self._save_workflow_plan(
                    project_id,
                    str(extra['workflowId']),
                    storyboard.model_copy(update={'idsFrozen': True}),
                )
            self._remember_place_receipt(project_id, cmd_id, req_fp, receipt, extra)
        return receipt, extra

    def expand_workflow_shots(
        self,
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
        return expand_workflow_shots(
            self,
            project_id,
            workflow_id=workflow_id,
            shot_keys=shot_keys,
            segment_id=segment_id,
            storyboard=storyboard,
            prepare_output_nodes=prepare_output_nodes,
            session=session,
            source=source,
            operation_id=operation_id,
            locale=locale,
        )

    def bind_workflow_models(
        self,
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
        return bind_workflow_models(
            self,
            project_id,
            workflow_id=workflow_id,
            item_ids=item_ids,
            image_model_config_id=image_model_config_id,
            video_model_config_id=video_model_config_id,
            session=session,
            source=source,
            operation_id=operation_id,
            locale=locale,
        )

    def unpack_workflow_clip(
        self,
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
        return unpack_workflow_clip(
            self,
            project_id,
            workflow_id=workflow_id,
            clip_item_id=clip_item_id,
            shot_key=shot_key,
            storyboard=storyboard,
            session=session,
            source=source,
            operation_id=operation_id,
            locale=locale,
        )

    def diff_storyboard(
        self,
        project_id: UUID,
        *,
        version: UUID,
        revision: StoryboardRevision,
        draft: BatchPreview | dict | str | None = None,
        storyboard: Storyboard | None = None,
        mode: StoryboardMode = 'text_only',
        locale: str | None = None,
    ) -> dict:
        snapshot = self.projects.snapshot(project_id)
        if draft is not None:
            raw = (
                draft
                if isinstance(draft, str)
                else draft.model_dump_json()
                if isinstance(draft, BatchPreview)
                else json.dumps(draft, ensure_ascii=False)
            )
            payload, _ = confirmed_storyboard(raw, version)
        else:
            cached = self._lookup_preview(project_id, version)
            if cached is not None:
                payload, _ = confirmed_storyboard(cached.model_dump_json(), version)
            elif storyboard is not None:
                img_cfg, vid_cfg, aud_cfg = self._resolve_style_models(storyboard, snapshot=snapshot)
                unpacked_keys = self._load_unpacked_shot_keys(project_id, snapshot)
                batch, _ = prepare_storyboard(
                    snapshot,
                    storyboard,
                    mode=mode,
                    image_model_config=img_cfg,
                    video_model_config=vid_cfg,
                    speech_model_config=aud_cfg,
                    unpacked_shot_keys=unpacked_keys,
                    locale=locale,
                )
                payload, _ = confirmed_storyboard(batch.model_dump_json(), version)
            else:
                raise storyboard_error('storyboard_draft')

        def read_text(asset_id: UUID) -> str | None:
            try:
                content = self.assets.read_text(project_id, asset_id)
                return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            except (ProjectError, ValueError):
                return None

        return storyboard_diff(snapshot, payload, revision, read_text)

    def sync_drama_timeline(
        self,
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
        return sync_drama_timeline(
            self,
            project_id,
            timeline_item_id=timeline_item_id,
            workflow_id=workflow_id,
            aspect_ratio=aspect_ratio,
            title=title,
            storyboard=storyboard,
            session=session,
            source=source,
            operation_id=operation_id,
            locale=locale,
        )

    def render_drama_final_cut(
        self,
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
        return render_drama_final_cut(
            self,
            project_id,
            timeline_item_id=timeline_item_id,
            workflow_id=workflow_id,
            aspect_ratio=aspect_ratio,
            title=title,
            storyboard=storyboard,
            session=session,
            source=source,
            operation_id=operation_id,
            locale=locale,
        )
