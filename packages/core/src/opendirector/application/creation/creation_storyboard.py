"""Thin authoritative application facade for the 4-stage Short Drama vertical slice."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator
from hashlib import sha256
import json
import re
from threading import Lock
from typing import Any
from uuid import UUID, uuid4, uuid5

from pydantic import Field

from opendirector.application.creation.creation_canvas import visible_item_ids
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
from opendirector.application.library.creation_assets import CreationAssets
from opendirector.domain.creation.base import Contract, digest
from opendirector.domain.creation.commands import BatchPayload, CommandReceipt, parse_command
from opendirector.domain.creation.contract_messages import contract_text
from opendirector.domain.creation.drama_canvas_projector import (
    confirmed_storyboard,
    prepare_storyboard,
    storyboard_diff,
    storyboard_placement_mode,
)
from opendirector.domain.creation.drama_clip_planner import extract_video_capability_profile
from opendirector.domain.creation.drama_diagnostics import (
    run_l5_gate_checklist,
    verify_draft_artifact_readback,
    verify_place_artifact_readback,
)
from opendirector.domain.creation.drama_registry import (
    DramaStyleSpec,
    StoryboardMode,
    StoryboardParseMode,
    compute_storyboard_blast_radius,
    infer_drama_locale,
    normalize_drama_locale,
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


def _diagnostic_locale(plan: Storyboard | None, locale: str | None) -> str:
    return normalize_drama_locale(locale) or (infer_drama_locale(plan.title, plan.overview) if plan else 'zh-CN')


class StoryboardDraftRequest(Contract):
    assetId: UUID | None = Field(default=None, description='Registered script or shot-list asset ID.')
    assetIds: tuple[UUID, ...] = Field(default=(), description='Ordered script or shot-list asset IDs.')
    text: str | None = Field(default=None, max_length=1024 * 1024, description='Raw script if no asset is registered.')
    title: str | None = Field(default=None, max_length=100, description='Optional title override.')
    style: DramaStyleSpec | None = Field(default=None, description='Style and model selection for the draft.')
    llmModelConfigId: UUID | None = Field(default=None, description='Selected text model configuration.')
    parseMode: StoryboardParseMode = Field(
        default='auto', description='Auto prefers a configured language model. Before confirmation use rule with registered assets.',
    )
    autoOptimizeTiming: bool = Field(default=False, description='Fit shot durations and split long dialogue.')
    adaptTargetToNaturalFloor: bool = Field(default=False, description='Allow extra time to preserve natural speech.')
    operationId: UUID | None = Field(default=None, description='Stable operation ID for registering raw text.')

    def draft_arguments(self) -> dict:
        return dict(
            asset_id=self.assetId,
            asset_ids=self.assetIds,
            text=self.text,
            title=self.title,
            style=self.style,
            llm_model_config_id=self.llmModelConfigId,
            parse_mode=self.parseMode,
            auto_optimize_timing=self.autoOptimizeTiming,
            adapt_target_to_natural_floor=self.adaptTargetToNaturalFloor,
            operation_id=self.operationId,
        )


class StoryboardRebreakSegmentRequest(Contract):
    storyboard: Storyboard = Field(description='Existing storyboard with registered segments.')
    segmentId: str = Field(min_length=1, max_length=100, description='Segment to revise in isolation.')
    directorNote: str | None = Field(default=None, max_length=2000, description='Direction for the selected segment.')
    instruction: str | None = Field(default=None, max_length=2000, description='Alternative to directorNote.')
    parseMode: StoryboardParseMode = Field(default='auto', description='Use rule to avoid a language model call.')
    llmModelConfigId: UUID | None = Field(default=None, description='Selected text model configuration.')


class CreationStoryboardService:
    """Thin facade orchestrating Stage 1 (Registry), Stage 2 (Shot Script), Stage 3 (Clip Planner), and Stage 4 (Compiler & Canvas Projection)."""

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
        self._preview_cache: OrderedDict[tuple[str, str], dict] = OrderedDict()
        self._place_receipt_cache: dict[tuple[str, str], dict] = {}
        self._cache_lock = Lock()
        state_root = getattr(projects, 'state_dir', None)
        if state_root is not None:
            self._state_dir = gateway().directory(gateway().child(state_root, 'storyboard-state'))
            self._state_dir.mkdir(parents=True, exist_ok=True)
        else:
            self._state_dir = None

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
        result: dict,
        operation_id: str,
    ) -> None:
        key = (str(project_id), str(version))
        plan_digest = digest(plan)
        record = {
            'batch': batch.model_dump(mode='json'),
            'planDigest': plan_digest,
            'storyboard': plan.model_dump(mode='json') if mode != 'text_only' else None,
            'mode': mode,
            'operationId': operation_id,
            'placementExtra': self._placement_metadata(mode, result),
            'l5Blockers': self._placement_blockers(result),
        }
        with self._cache_lock:
            self._preview_cache[key] = record
            self._preview_cache.move_to_end(key)
            while len(self._preview_cache) > 64:
                self._preview_cache.popitem(last=False)
        self._write_state_json(f'preview-{project_id}-{version}.json', record)
        self._write_state_json(
            f'last-preview-{project_id}.json',
            {
                'projectId': str(project_id),
                'planDigest': plan_digest,
                'mode': mode,
                'confirmedVersion': str(version),
                'operationId': operation_id,
                'eventCursor': batch.eventCursor,
            },
        )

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

    def _save_workflow_plan(self, project_id: UUID, workflow_id: str, plan: Storyboard) -> None:
        state_name = f'wfplan-{project_id}-{workflow_id}.json'
        payload: dict = {'workflowId': workflow_id, 'storyboard': plan.model_dump(mode='json')}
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

    @staticmethod
    def script_command(project_id: UUID, operation_id: UUID | None, text: str | None, title: str | None, locale=None):
        cleaned_text = (text or '').strip()
        if not cleaned_text:
            raise storyboard_error('storyboard_script_empty', locale)
        inferred_loc = infer_drama_locale(title, cleaned_text[:1000], fallback=locale)
        default_doc_name = 'Short Drama Script' if inferred_loc == 'en-US' else '短剧剧本'
        doc_title = (title or default_doc_name).strip()[:80] or default_doc_name
        safe_filename = re.sub(r'[/\\\x00-\x1f]+', '_', doc_title).strip('. ') or 'script'
        if not safe_filename.lower().endswith(('.md', '.txt')):
            safe_filename += '.md'
        return parse_command(
            dict(
                commandId=operation_id or uuid4(),
                projectId=project_id,
                type='asset.writeText',
                payload=dict(name=safe_filename, text=cleaned_text),
            )
        )

    @staticmethod
    def registered_script_id(receipt: CommandReceipt) -> UUID:
        if receipt.status == 'rejected':
            issue = receipt.issues[0]
            raise ProjectError(issue.message, 409, code=issue.code)
        for changed in receipt.changed:
            if changed.objectType == 'asset':
                return changed.id
        raise storyboard_error('storyboard_source')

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
        if (asset_id is not None or asset_ids) and (text or '').strip():
            raise storyboard_error('storyboard_source_conflict', locale)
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
            command = self.script_command(project_id, operation_id, text, title, locale)
            receipt = self.assets.write_text(command, session=session, source=source)
            ordered_ids.append(self.registered_script_id(receipt))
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
        ui_loc_final = _diagnostic_locale(storyboard, locale)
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
            and self._is_l5_gate_honestly_verified(l5_final)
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

    @staticmethod
    def _is_l5_gate_honestly_verified(l5_gate: Any) -> bool:
        return bool(
            l5_gate.passed
            and l5_gate.missingDialogueCount == 0
            and not any(
                it.code in {'l4_missing_first_frame', 'l4_missing_action_landing'}
                for it in l5_gate.items
            )
        )

    @staticmethod
    def _ten_column_breakdown_note(ui_loc: str, verified: bool) -> tuple[str, ...]:
        if verified:
            return (
                ('已识别 10 列导演分镜总表，完成无损直通映射与 L5 三轮校验。',)
                if ui_loc == 'zh-CN'
                else ('Detected 10-column director storyboard table; mapped losslessly with L5 3-pass verification.',)
            )
        return (
            ('已识别 10 列导演分镜总表并完成直通映射，L5 校验发现待处理项。',)
            if ui_loc == 'zh-CN'
            else ('Detected 10-column director storyboard table; L5 verification found blocking issues.',)
        )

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
            ui_loc = _diagnostic_locale(storyboard, locale)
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
            l5_gate_10col = run_l5_gate_checklist(
                storyboard,
                snapshot=self.projects.snapshot(project_id),
                locale=ui_loc,
            )
            verified_10col = self._is_l5_gate_honestly_verified(l5_gate_10col)
            yield {
                'type': 'verifying',
                'attempt': 1,
                'verified': verified_10col,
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
                harnessValidated=verified_10col,
                repairAttempts=0,
                notes=self._ten_column_breakdown_note(ui_loc, verified_10col),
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
            ui_loc = _diagnostic_locale(storyboard, locale)
            rule_notes: tuple[str, ...] = ()
            if parse_mode == 'auto':
                rule_notes = (
                    ('当前未配置可用的对话/文本大模型，已使用确定性规则拆镜。',)
                    if ui_loc == 'zh-CN'
                    else ('No configured chat/text language model was found; used deterministic rule breakdown.',)
                )
            all_rule_shots = [sh for sc in storyboard.scenes for sh in sc.shots]
            l5_gate_rule = run_l5_gate_checklist(
                storyboard,
                snapshot=self.projects.snapshot(project_id),
                locale=ui_loc,
            )
            verified_rule = self._is_l5_gate_honestly_verified(l5_gate_rule)
            yield {
                'type': 'verifying',
                'attempt': 1,
                'verified': verified_rule,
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
                harnessValidated=verified_rule,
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
            ui_loc = _diagnostic_locale(storyboard, locale)
            l5_sync_10col = run_l5_gate_checklist(
                storyboard,
                snapshot=self.projects.snapshot(project_id),
                locale=ui_loc,
            )
            verified_sync_10col = self._is_l5_gate_honestly_verified(l5_sync_10col)
            breakdown_meta = StoryboardBreakdownMeta(
                engine='rule',
                modelName=None,
                harnessValidated=verified_sync_10col,
                repairAttempts=0,
                notes=self._ten_column_breakdown_note(ui_loc, verified_sync_10col),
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
            ui_loc = _diagnostic_locale(storyboard, locale)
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
        request: StoryboardRebreakSegmentRequest,
        *,
        locale: str | None = None,
    ) -> dict:
        resolved_llm = resolve_drama_llm_config(
            self.configs,
            llm_model_config_id=request.llmModelConfigId,
            parse_mode=request.parseMode,
            locale=locale,
            has_custom_completer=(self._llm_complete is not None),
        )
        updated_sb, meta = rebreak_l3_segment(
            request.storyboard,
            request.segmentId,
            config=resolved_llm,
            parse_mode=request.parseMode,
            director_note=request.directorNote if request.directorNote is not None else request.instruction,
            locale=locale,
            llm_complete=self._llm_complete,
        )
        ui_loc = _diagnostic_locale(updated_sb, locale)
        existing_draft = self._read_state_json(f'draft-{project_id}.json')
        preserved_ids: list[UUID] = []
        if isinstance(existing_draft, dict) and isinstance(existing_draft.get('sourceAssetIds'), list):
            for raw_aid in existing_draft['sourceAssetIds']:
                try:
                    uid = UUID(str(raw_aid))
                except ValueError:
                    continue
                if uid not in preserved_ids:
                    preserved_ids.append(uid)
        if not preserved_ids:
            for sc_obj in updated_sb.scenes:
                for sh_obj in sc_obj.shots:
                    for cit in sh_obj.sources:
                        if cit.assetId not in preserved_ids:
                            preserved_ids.append(cit.assetId)
        self._save_draft_plan(project_id, preserved_ids, updated_sb)
        persisted_rebroken = self._load_draft_plan(project_id)
        snap = self.projects.snapshot(project_id)
        rebreak_readback = verify_draft_artifact_readback(
            updated_sb,
            persisted_rebroken,
            snap,
            expected_source_asset_ids=tuple(preserved_ids) if preserved_ids else None,
            locale=ui_loc,
        )
        warnings = check_storyboard_dialogue_timing(updated_sb)
        l5_gate = run_l5_gate_checklist(updated_sb, snapshot=snap, locale=ui_loc)
        honest_verified = bool(
            meta.harnessValidated
            and rebreak_readback.passed
            and self._is_l5_gate_honestly_verified(l5_gate)
        )
        if meta.harnessValidated != honest_verified:
            meta = meta.model_copy(update={'harnessValidated': honest_verified})
        blast = compute_storyboard_blast_radius(updated_sb, snap)
        total_ms = sum(sh.durationMs for sc in updated_sb.scenes for sh in sc.shots)
        return dict(
            projectId=str(project_id),
            segmentId=request.segmentId,
            storyboard=updated_sb.model_dump(mode='json'),
            totalDurationMs=total_ms,
            formattedDuration=format_mm_ss(total_ms),
            timingWarnings=warnings,
            l5Checklist=l5_gate.model_dump(mode='json'),
            readbackVerification=rebreak_readback.model_dump(mode='json'),
            blastRadius=blast.model_dump(mode='json'),
            breakdownMeta=meta.model_dump(mode='json'),
        )

    def _prepare(
        self, snapshot: ProjectSnapshot, plan: Storyboard, mode: StoryboardMode,
        locale: str | None, shot: int | None = None,
    ) -> tuple[BatchPreview, dict]:
        if mode == 'text_only':
            return prepare_storyboard(snapshot, plan, shot, mode=mode, locale=locale)
        image, video, speech = self._resolve_style_models(plan, snapshot=snapshot)
        return prepare_storyboard(
            snapshot, plan, shot, mode=mode, locale=locale,
            image_model_config=image, video_model_config=video, speech_model_config=speech,
        )

    @staticmethod
    def _placement_metadata(mode: StoryboardMode, result: dict) -> dict:
        if mode == 'text_only':
            return {'mode': mode}
        return {
            'mode': mode,
            'workflowId': result['workflowId'],
            'assetPlacements': result['assets'],
            'shotPlacements': result['shots'],
            'clipPlans': result['clipPlans'],
            'anchorReconciliation': result.get('anchorReconciliation'),
        }

    def _recoverable_committed_placement(
        self,
        project_id: UUID,
        snapshot: ProjectSnapshot,
        plan: Storyboard,
        mode: StoryboardMode,
    ) -> dict | None:
        candidate_digests = {
            digest(plan),
            digest(plan.model_copy(update={'idsFrozen': False})),
            digest(plan.model_copy(update={'idsFrozen': True})),
        }
        for state_file in (f'last-committed-{project_id}.json', f'last-preview-{project_id}.json'):
            rec = self._read_state_json(state_file)
            if not isinstance(rec, dict):
                continue
            if rec.get('planDigest') not in candidate_digests or rec.get('mode') != mode:
                continue
            raw_op = rec.get('operationId')
            raw_ver = rec.get('confirmedVersion')
            if not raw_op or not raw_ver:
                continue
            try:
                op_uuid = UUID(str(raw_op))
                ver_uuid = UUID(str(raw_ver))
            except ValueError:
                continue
            stored = self._lookup_place_receipt(project_id, op_uuid)
            if not isinstance(stored, dict):
                continue
            receipt = stored.get('receipt')
            if not isinstance(receipt, dict) or receipt.get('status') != 'applied':
                continue
            if receipt.get('eventCursor') != snapshot.eventCursor:
                continue
            extra = stored.get('extra') if isinstance(stored.get('extra'), dict) else {}
            return {
                'operationId': str(op_uuid),
                'confirmedVersion': str(ver_uuid),
                **({'workflowId': extra['workflowId']} if extra.get('workflowId') else {}),
            }
        return None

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
        batch, result = self._prepare(snapshot, plan, mode, locale, shot)
        if shot is None:
            default_op_id = str(result['version'])
            committed = self._recoverable_committed_placement(project_id, snapshot, plan, mode)
            result = {
                **result,
                'operationId': committed['operationId'] if committed else default_op_id,
                **({'committedPlacement': committed} if committed else {}),
            }
            self._remember_preview(
                project_id,
                result['version'],
                batch,
                plan=plan,
                mode=mode,
                result=result,
                operation_id=committed['operationId'] if committed else default_op_id,
            )
            if include_draft:
                lossless_bare_batch = False
                if mode == 'text_only':
                    try:
                        reconstructed = self._reconstruct_text_only_storyboard(batch, locale)
                        lossless_bare_batch = digest(reconstructed) == digest(plan)
                    except ProjectError:
                        lossless_bare_batch = False
                draft_out = (
                    batch.model_dump(mode='json')
                    if lossless_bare_batch
                    else {
                        'batch': batch.model_dump(mode='json'),
                        'storyboard': plan.model_dump(mode='json'),
                        'mode': mode,
                    }
                )
                result = {**result, 'draft': draft_out}
        return batch, result

    @staticmethod
    def _parse_supplied_draft(
        draft: BatchPreview | dict | str,
        storyboard: Storyboard | None,
        locale: str | None = None,
    ) -> tuple[BatchPreview, Storyboard | None]:
        embedded_plan = storyboard
        try:
            if isinstance(draft, BatchPreview):
                return draft, embedded_plan
            if isinstance(draft, str):
                if len(draft.encode('utf-8')) > 4 * 1024 * 1024:
                    raise storyboard_error('storyboard_draft', locale)
                parsed = json.loads(draft)
            elif isinstance(draft, dict):
                raw_len = len(json.dumps(draft, ensure_ascii=False).encode('utf-8'))
                if raw_len > 4 * 1024 * 1024:
                    raise storyboard_error('storyboard_draft', locale)
                parsed = draft
            else:
                raise storyboard_error('storyboard_draft', locale)
            if not isinstance(parsed, dict):
                raise storyboard_error('storyboard_draft', locale)
            if 'batch' in parsed and isinstance(parsed.get('batch'), dict):
                if embedded_plan is None and parsed.get('storyboard') is not None:
                    embedded_plan = Storyboard.model_validate(parsed['storyboard'])
                return BatchPreview.model_validate(parsed['batch']), embedded_plan
            return BatchPreview.model_validate(parsed), embedded_plan
        except ProjectError:
            raise
        except (ValueError, TypeError) as err:
            raise storyboard_error('storyboard_draft', locale) from err

    @staticmethod
    def _reconstruct_text_only_storyboard(
        batch: BatchPreview,
        locale: str | None = None,
    ) -> Storyboard:
        from opendirector.domain.creation.drama_script import Citation, Scene, Shot

        def strip_timed_title(raw_title: str) -> tuple[str, int]:
            label, sep, tail = raw_title.rpartition(' · ')
            if not sep or not tail.endswith(' s'):
                raise storyboard_error('storyboard_draft', locale)
            sec_val = float(tail[:-2].strip())
            dur_ms = round(sec_val * 1000)
            if not label or dur_ms <= 0:
                raise storyboard_error('storyboard_draft', locale)
            return label, dur_ms

        ops = batch.payload.operations
        if len(ops) < 4 or not all(op.type == 'canvas.show' for op in ops):
            raise storyboard_error('storyboard_draft', locale)
        items = [op.payload.item for op in ops]
        src_card, overview_card = items[0], items[1]
        source_by_label: dict[int, UUID] = {}
        for block in (src_card.binding.manualText or '').split('\n\n'):
            m_src = re.match(r'^(\d+)\.\s+.+\s·\s([0-9a-fA-F\-]{36})$', block.strip())
            if not m_src:
                raise storyboard_error('storyboard_draft', locale)
            source_by_label[int(m_src.group(1))] = UUID(m_src.group(2))
        if not source_by_label:
            raise storyboard_error('storyboard_draft', locale)

        plan_title, _ = strip_timed_title(overview_card.title)
        plan_overview = overview_card.binding.manualText or ''
        groups_by_id: OrderedDict[UUID, tuple[str, list[Shot]]] = OrderedDict()
        for item in items[2:]:
            if item.kind == 'group':
                sc_title, _ = strip_timed_title(item.title)
                groups_by_id[item.id] = (sc_title, [])
            elif item.parentId in groups_by_id:
                sh_num, sh_dur = strip_timed_title(item.title)
                paragraphs = (item.binding.manualText or '').split('\n\n')
                cits: list[Citation] = []
                while paragraphs:
                    m_cit = re.match(r'^\[(\d+)\]\s+(.+)$', paragraphs[-1].strip())
                    if not m_cit:
                        break
                    lbl_idx = int(m_cit.group(1))
                    if lbl_idx not in source_by_label:
                        raise storyboard_error('storyboard_draft', locale)
                    cits.append(Citation(assetId=source_by_label[lbl_idx], locator=m_cit.group(2).strip()))
                    paragraphs.pop()
                cits.reverse()
                sh_text = '\n\n'.join(paragraphs)
                if not cits or not sh_text.strip():
                    raise storyboard_error('storyboard_draft', locale)
                groups_by_id[item.parentId][1].append(
                    Shot(number=sh_num, durationMs=sh_dur, text=sh_text, sources=tuple(cits))
                )
            else:
                raise storyboard_error('storyboard_draft', locale)
        scenes = tuple(
            Scene(title=sc_title, shots=tuple(sc_shots))
            for sc_title, sc_shots in groups_by_id.values()
            if sc_shots
        )
        if not scenes:
            raise storyboard_error('storyboard_draft', locale)
        return Storyboard(title=plan_title, overview=plan_overview, scenes=scenes)

    @staticmethod
    def _place_request_fingerprint(
        confirmed_version: UUID,
        mode: StoryboardMode,
        storyboard: Storyboard | None,
        draft: BatchPreview | dict | str | None,
    ) -> str:
        draft_fp: str | None = None
        eff_storyboard = storyboard
        if draft is not None:
            parsed_batch, eff_storyboard = CreationStoryboardService._parse_supplied_draft(draft, storyboard)
            draft_fp = sha256(parsed_batch.model_dump_json().encode('utf-8')).hexdigest()
        payload = {
            'confirmedVersion': str(confirmed_version),
            'mode': mode,
            'storyboardDigest': digest(eff_storyboard) if eff_storyboard is not None else None,
            'draftFingerprint': draft_fp,
        }
        return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()

    @staticmethod
    def _placement_blockers(preview: dict) -> list[str]:
        return [item['code'] for item in preview['l5Checklist']['items'] if item['severity'] == 'blocker']

    @staticmethod
    def _check_placement(blockers: list[str], locale: str | None) -> None:
        if blockers:
            code = 'storyboard_asset_reference' if 'l2_unregistered_asset_ref' in blockers else 'storyboard_l5_blocked'
            raise storyboard_error(code, locale)

    @staticmethod
    def _matches_reprepared_text_only_batch(
        supplied: BatchPreview,
        reprepared: BatchPreview,
        existing_canvas_ids: set[UUID],
    ) -> bool:
        if (
            supplied.projectId != reprepared.projectId
            or supplied.eventCursor != reprepared.eventCursor
            or len(supplied.payload.operations) != len(reprepared.payload.operations)
        ):
            return False
        id_map: dict[UUID, UUID] = {}
        seen_supplied_ids: set[UUID] = set()
        for sup_op, rep_op in zip(supplied.payload.operations, reprepared.payload.operations, strict=True):
            if (
                sup_op.type != 'canvas.show'
                or rep_op.type != 'canvas.show'
                or sup_op.payload.positionSpace != rep_op.payload.positionSpace
            ):
                return False
            sup_item = sup_op.payload.item
            rep_item = rep_op.payload.item
            if sup_item.id in seen_supplied_ids or sup_item.id in existing_canvas_ids:
                return False
            seen_supplied_ids.add(sup_item.id)
            id_map[rep_item.id] = sup_item.id
            expected_parent = id_map.get(rep_item.parentId) if rep_item.parentId is not None else None
            if sup_item.parentId != expected_parent:
                return False
            if sup_item.model_copy(update={'id': rep_item.id, 'parentId': rep_item.parentId}) != rep_item:
                return False
        return True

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
        supplied = None
        if draft is not None:
            supplied, storyboard = self._parse_supplied_draft(draft, storyboard, locale)
            try:
                payload, _ = confirmed_storyboard(supplied.model_dump_json(), confirmed_version)
            except (ValueError, TypeError) as err:
                raise storyboard_error('storyboard_draft', locale) from err
            if supplied.projectId != project_id or storyboard_placement_mode(payload) != mode:
                raise ContractError('preview_expired', contract_text('preview_expired'), project_id)

        cached = self._preview_data(project_id, confirmed_version)
        if cached is not None and (supplied is None or storyboard is None):
            if cached['mode'] != mode or (storyboard is not None and digest(storyboard) != cached['planDigest']):
                raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
            if 'l5Blockers' not in cached:
                raise storyboard_error('storyboard_draft', locale)
            self._check_placement(cached['l5Blockers'], locale)
            batch = BatchPreview.model_validate(cached['batch'])
            payload, fingerprint = confirmed_storyboard(batch.model_dump_json(), confirmed_version)
            return payload, fingerprint, dict(cached['placementExtra'])

        is_reconstructed_legacy = False
        if storyboard is None and supplied is not None and mode == 'text_only':
            saved_plan = self._load_draft_plan(project_id)
            if saved_plan is not None:
                snap_saved = self.projects.snapshot(project_id).model_copy(
                    update={'eventCursor': supplied.eventCursor}
                )
                try:
                    cand_batch, _ = self._prepare(snap_saved, saved_plan, mode, locale)
                    if uuid5(cand_batch.projectId, digest(cand_batch)) == confirmed_version:
                        storyboard = saved_plan
                except ProjectError:
                    storyboard = None
            if storyboard is None:
                storyboard = self._reconstruct_text_only_storyboard(supplied, locale)
                is_reconstructed_legacy = True

        if storyboard is None:
            raise storyboard_error('storyboard_draft', locale)
        live_snapshot = self.projects.snapshot(project_id)
        snapshot = (
            live_snapshot.model_copy(update={'eventCursor': supplied.eventCursor})
            if supplied is not None and not is_reconstructed_legacy
            else live_snapshot
        )
        batch, result = self._prepare(snapshot, storyboard, mode, locale)
        if uuid5(batch.projectId, digest(batch)) != confirmed_version:
            if (
                is_reconstructed_legacy
                and supplied is not None
                and self._matches_reprepared_text_only_batch(
                    supplied,
                    batch,
                    {it.id for it in live_snapshot.canvasItems},
                )
            ):
                payload, fingerprint = confirmed_storyboard(supplied.model_dump_json(), confirmed_version)
                self._check_placement(self._placement_blockers(result), locale)
                return payload, fingerprint, self._placement_metadata(mode, result)
            raise ContractError('preview_expired', contract_text('preview_expired'), project_id)
        payload, fingerprint = confirmed_storyboard(batch.model_dump_json(), confirmed_version)
        self._check_placement(self._placement_blockers(result), locale)
        return payload, fingerprint, self._placement_metadata(mode, result)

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
        if storyboard is None and draft is not None:
            _, storyboard = self._parse_supplied_draft(draft, storyboard, locale)
        storyboard = self._confirmed_plan(project_id, confirmed_version, mode, storyboard)
        extra: dict = dict(meta) if (meta and mode in {'workbench_workflow', 'progressive_workflow'}) else {'mode': mode}
        if receipt.status == 'applied':
            if mode in {'workbench_workflow', 'progressive_workflow'}:
                extra['idsFrozen'] = True
            persisted_snap = self.projects.snapshot(project_id)
            created_canvas_ids = [
                str(op.payload.item.id)
                for op in command.payload.operations
                if op.type in {'canvas.show', 'canvas.createGeneration'}
            ]
            extra['placedItemIds'] = created_canvas_ids
            from opendirector.domain.creation.drama_canvas_projector import _extract_expected_node_contracts

            readback_meta = {
                **extra,
                'expectedNodeContracts': _extract_expected_node_contracts(command.payload.operations),
            }
            place_readback = verify_place_artifact_readback(
                persisted_snap,
                expected_meta=readback_meta,
                mode=mode,
                expected_item_ids=created_canvas_ids,
                locale=_diagnostic_locale(storyboard, locale),
            )
            extra['readbackVerification'] = place_readback.model_dump(mode='json')
            if storyboard is not None and extra.get('workflowId'):
                self._save_workflow_plan(
                    project_id,
                    str(extra['workflowId']),
                    storyboard.model_copy(update={'idsFrozen': True}),
                )
            self._remember_place_receipt(project_id, cmd_id, req_fp, receipt, extra)
            last_prev = self._read_state_json(f'last-preview-{project_id}.json')
            fallback_digest = (
                last_prev.get('planDigest')
                if isinstance(last_prev, dict) and last_prev.get('confirmedVersion') == str(confirmed_version)
                else None
            )
            committed_plan_digest = digest(storyboard) if storyboard is not None else fallback_digest
            if committed_plan_digest:
                self._write_state_json(
                    f'last-committed-{project_id}.json',
                    {
                        'projectId': str(project_id),
                        'planDigest': committed_plan_digest,
                        'mode': mode,
                        'confirmedVersion': str(confirmed_version),
                        'operationId': str(cmd_id),
                        'eventCursor': receipt.eventCursor,
                    },
                )
        return receipt, extra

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
            supplied_diff, _ = self._parse_supplied_draft(draft, storyboard, locale)
            try:
                payload, _ = confirmed_storyboard(supplied_diff.model_dump_json(), version)
            except (ValueError, TypeError) as err:
                raise storyboard_error('storyboard_draft', locale) from err
        else:
            cached = self._preview_data(project_id, version)
            if cached is not None:
                payload, _ = confirmed_storyboard(json.dumps(cached['batch']), version)
            elif storyboard is not None:
                batch, _ = self._prepare(snapshot, storyboard, mode, locale)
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
