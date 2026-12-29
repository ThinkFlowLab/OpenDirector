"""HTTP endpoints for short-drama storyboard drafting, preview, placement, diff, and rough-cut timeline sync."""
import asyncio
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from opendirector.application.creation.creation_storyboard import CreationStoryboardService
from opendirector.domain.creation.commands import CommandReceipt
from opendirector.domain.creation.storyboard import (
    DramaAspectRatio,
    DramaStyleSpec,
    ShotChange,
    Storyboard,
    StoryboardMode,
    StoryboardParseMode,
    StoryboardRevision,
    storyboard_error,
)
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.projects import ProjectError
from opendirector_api.event_hub import ProjectEventHub
from opendirector_api.localization import localized_error, localized_receipt


class StoryboardDraftRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    assetId: UUID | None = None
    assetIds: tuple[UUID, ...] = ()
    text: str | None = Field(default=None, max_length=1024 * 1024)
    title: str | None = Field(default=None, max_length=100)
    style: DramaStyleSpec | None = None
    llmModelConfigId: UUID | None = None
    parseMode: StoryboardParseMode = 'auto'
    autoOptimizeTiming: bool = False
    adaptTargetToNaturalFloor: bool = False
    operationId: UUID | None = None


class StoryboardPreviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    storyboard: Storyboard
    shot: int | None = None
    mode: StoryboardMode = 'text_only'
    includeDraft: bool = False

    @model_validator(mode='before')
    @classmethod
    def accept_flat_storyboard(cls, value: Any) -> Any:
        if isinstance(value, dict) and 'storyboard' not in value and 'scenes' in value:
            plan_keys = {
                'title',
                'overview',
                'scenes',
                'style',
                'assets',
                'episodeId',
                'idsFrozen',
                'l1Constitution',
                'l3Segments',
                'expectedBeatSources',
                'expectedSpokenLines',
                'visualMotifPolarity',
            }
            plan_part = {k: v for k, v in value.items() if k in plan_keys}
            outer_part = {k: v for k, v in value.items() if k not in plan_keys}
            return {**outer_part, 'storyboard': plan_part}
        return value


class StoryboardPlaceRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    confirmedVersion: UUID
    mode: StoryboardMode = 'text_only'
    storyboard: Storyboard | None = None
    draft: dict[str, Any] | str | None = None
    operationId: UUID | None = None

    @model_validator(mode='before')
    @classmethod
    def accept_version_alias(cls, value: Any) -> Any:
        if isinstance(value, dict) and 'confirmedVersion' not in value and 'version' in value:
            copied = dict(value)
            copied['confirmedVersion'] = copied.pop('version')
            return copied
        return value


class StoryboardDiffRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    version: UUID
    changes: tuple[ShotChange, ...]
    draft: dict[str, Any] | str | None = None
    storyboard: Storyboard | None = None
    mode: StoryboardMode = 'text_only'

    @model_validator(mode='before')
    @classmethod
    def accept_aliases(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        copied = dict(value)
        if 'version' not in copied and 'confirmedVersion' in copied:
            copied['version'] = copied.pop('confirmedVersion')
        if 'changes' not in copied and isinstance(copied.get('revision'), dict) and 'changes' in copied['revision']:
            revision_obj = copied.pop('revision')
            copied['changes'] = revision_obj['changes']
        return copied


class StoryboardSyncTimelineRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    timelineItemId: UUID | None = None
    workflowId: str | None = Field(default=None, max_length=100)
    aspectRatio: DramaAspectRatio | None = None
    title: str | None = Field(default=None, max_length=255)
    storyboard: Storyboard | None = None
    operationId: UUID | None = None


class StoryboardRebreakSegmentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    storyboard: Storyboard
    segmentId: str = Field(min_length=1, max_length=100)
    directorNote: str | None = Field(default=None, max_length=2000)
    instruction: str | None = Field(default=None, max_length=2000)
    parseMode: StoryboardParseMode = 'auto'
    llmModelConfigId: UUID | None = None


class StoryboardExpandShotsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    workflowId: str | None = Field(default=None, max_length=100)
    shotKeys: tuple[str, ...] = ()
    segmentId: str | None = Field(default=None, max_length=100)
    storyboard: Storyboard | None = None
    prepareOutputNodes: bool = False
    operationId: UUID | None = None


class StoryboardBindModelsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    workflowId: str | None = Field(default=None, max_length=100)
    itemIds: tuple[UUID, ...] = ()
    imageModelConfigId: UUID | None = None
    videoModelConfigId: UUID | None = None
    operationId: UUID | None = None


class StoryboardRenderCutRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    timelineItemId: UUID | None = None
    workflowId: str | None = Field(default=None, max_length=100)
    aspectRatio: DramaAspectRatio | None = None
    title: str | None = Field(default=None, max_length=255)
    storyboard: Storyboard | None = None
    operationId: UUID | None = None


class StoryboardUnpackClipRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    workflowId: str | None = Field(default=None, max_length=100)
    clipItemId: UUID | None = None
    shotKey: str | None = Field(default=None, max_length=200)
    storyboard: Storyboard | None = None
    operationId: UUID | None = None


def register_storyboard_routes(
    router: APIRouter,
    projects,
    hub: ProjectEventHub,
    service: CreationStoryboardService | None = None,
    configs=None,
    availability=None,
) -> APIRouter:
    storyboard_service = service or CreationStoryboardService(projects, configs=configs, availability=availability)
    tags = ['Short-drama storyboard']

    @router.post('/projects/{project_id}/storyboard/draft', tags=tags)
    async def draft_storyboard(
        project_id: UUID,
        value: StoryboardDraftRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        wrote_text_asset = not value.assetId and not value.assetIds and bool((value.text or '').strip())
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        result = await run_in_threadpool(
            storyboard_service.draft_from_script,
            project_id,
            asset_id=value.assetId,
            asset_ids=value.assetIds,
            text=value.text,
            title=value.title,
            style=value.style,
            llm_model_config_id=value.llmModelConfigId,
            parse_mode=value.parseMode,
            auto_optimize_timing=value.autoOptimizeTiming,
            adapt_target_to_natural_floor=value.adaptTargetToNaturalFloor,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if wrote_text_asset:
            hub.publish_commit(project_id)
        return result

    @router.post('/projects/{project_id}/storyboard/draft/stream', tags=tags)
    async def draft_storyboard_stream(
        project_id: UUID,
        value: StoryboardDraftRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        prepared = await run_in_threadpool(
            storyboard_service.prepare_draft_context,
            project_id,
            asset_id=value.assetId,
            asset_ids=value.assetIds,
            text=value.text,
            title=value.title,
            style=value.style,
            llm_model_config_id=value.llmModelConfigId,
            parse_mode=value.parseMode,
            auto_optimize_timing=value.autoOptimizeTiming,
            adapt_target_to_natural_floor=value.adaptTargetToNaturalFloor,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if prepared.get('wroteTextAsset'):
            hub.publish_commit(project_id)

        async def event_lines():
            queue: asyncio.Queue[str | None] = asyncio.Queue()

            async def produce():
                try:
                    async for ev in storyboard_service.stream_prepared_draft(prepared):
                        await queue.put(json.dumps(ev, ensure_ascii=False) + '\n')
                except asyncio.CancelledError:
                    raise
                except ProjectError as exc:
                    err_code = exc.code or 'storyboard_llm_failed'
                    err_detail = localized_error(
                        request,
                        chinese=str(exc),
                        status=exc.status,
                        code=err_code,
                    )
                    await queue.put(
                        json.dumps(
                            {
                                'type': 'error',
                                'status': exc.status,
                                'code': err_code,
                                'detail': err_detail,
                            },
                            ensure_ascii=False,
                        )
                        + '\n'
                    )
                finally:
                    await queue.put(None)

            producer = asyncio.create_task(produce())
            try:
                while True:
                    if await request.is_disconnected():
                        producer.cancel()
                        break
                    try:
                        line = await asyncio.wait_for(queue.get(), timeout=0.25)
                    except asyncio.TimeoutError:
                        continue
                    if line is None:
                        break
                    yield line
            finally:
                if not producer.done():
                    producer.cancel()
                try:
                    await producer
                except (asyncio.CancelledError, Exception):
                    pass

        return StreamingResponse(
            event_lines(),
            media_type='application/x-ndjson',
            headers={
                'Cache-Control': 'no-store, no-transform',
                'X-Accel-Buffering': 'no',
            },
        )

    @router.post('/projects/{project_id}/storyboard/preview', tags=tags)
    async def preview_storyboard_route(
        project_id: UUID,
        value: StoryboardPreviewRequest,
        request: Request,
    ):
        req_locale = request.headers.get('accept-language')

        def run():
            _, result = storyboard_service.preview_storyboard(
                project_id,
                value.storyboard,
                shot=value.shot,
                mode=value.mode,
                include_draft=value.includeDraft,
                locale=req_locale,
            )
            return result

        return await run_in_threadpool(run)

    @router.post('/projects/{project_id}/storyboard/place', tags=tags)
    async def place_storyboard_route(
        project_id: UUID,
        value: StoryboardPlaceRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        receipt, extra = await run_in_threadpool(
            storyboard_service.place_storyboard,
            project_id,
            confirmed_version=value.confirmedVersion,
            mode=value.mode,
            storyboard=value.storyboard,
            draft=value.draft,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if receipt.status == 'rejected':
            issue = receipt.issues[0]
            raise ContractError(issue.code, issue.message, issue.objectId)
        if receipt.status in {'applied', 'accepted'}:
            hub.publish_commit(project_id)
        localized = localized_receipt(request, receipt).model_dump(mode='json')
        return {**localized, **extra}

    @router.post('/projects/{project_id}/storyboard/diff', tags=tags)
    async def diff_storyboard_route(
        project_id: UUID,
        value: StoryboardDiffRequest,
        request: Request,
    ):
        try:
            revision = StoryboardRevision(changes=value.changes)
        except ValueError as error:
            raise storyboard_error('storyboard_revision') from error
        req_locale = request.headers.get('accept-language')
        return await run_in_threadpool(
            storyboard_service.diff_storyboard,
            project_id,
            version=value.version,
            revision=revision,
            draft=value.draft,
            storyboard=value.storyboard,
            mode=value.mode,
            locale=req_locale,
        )

    @router.post('/projects/{project_id}/storyboard/sync-timeline', tags=tags)
    async def sync_storyboard_timeline_route(
        project_id: UUID,
        value: StoryboardSyncTimelineRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        result = await run_in_threadpool(
            storyboard_service.sync_drama_timeline,
            project_id,
            timeline_item_id=value.timelineItemId,
            workflow_id=value.workflowId,
            aspect_ratio=value.aspectRatio,
            title=value.title,
            storyboard=value.storyboard,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if result.get('status') in {'applied', 'accepted'}:
            hub.publish_commit(project_id)
        if result.get('receipt') is not None:
            receipt_obj = CommandReceipt.model_validate(result['receipt'])
            result['receipt'] = localized_receipt(request, receipt_obj).model_dump(mode='json')
        return result

    @router.post('/projects/{project_id}/storyboard/rebreak-segment', tags=tags)
    async def rebreak_storyboard_segment_route(
        project_id: UUID,
        value: StoryboardRebreakSegmentRequest,
        request: Request,
    ):
        req_locale = request.headers.get('accept-language')
        return await run_in_threadpool(
            storyboard_service.rebreak_segment,
            project_id,
            storyboard=value.storyboard,
            segment_id=value.segmentId,
            director_note=value.directorNote if value.directorNote is not None else value.instruction,
            parse_mode=value.parseMode,
            llm_model_config_id=value.llmModelConfigId,
            locale=req_locale,
        )

    @router.post('/projects/{project_id}/storyboard/expand-shots', tags=tags)
    async def expand_storyboard_shots_route(
        project_id: UUID,
        value: StoryboardExpandShotsRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        result = await run_in_threadpool(
            storyboard_service.expand_workflow_shots,
            project_id,
            workflow_id=value.workflowId,
            shot_keys=value.shotKeys,
            segment_id=value.segmentId,
            storyboard=value.storyboard,
            prepare_output_nodes=value.prepareOutputNodes,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if result.get('status') in {'applied', 'accepted'}:
            hub.publish_commit(project_id)
        if result.get('receipt') is not None:
            receipt_obj = CommandReceipt.model_validate(result['receipt'])
            result['receipt'] = localized_receipt(request, receipt_obj).model_dump(mode='json')
        return result

    @router.post('/projects/{project_id}/storyboard/bind-models', tags=tags)
    async def bind_storyboard_models_route(
        project_id: UUID,
        value: StoryboardBindModelsRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        result = await run_in_threadpool(
            storyboard_service.bind_workflow_models,
            project_id,
            workflow_id=value.workflowId,
            item_ids=value.itemIds,
            image_model_config_id=value.imageModelConfigId,
            video_model_config_id=value.videoModelConfigId,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if result.get('status') in {'applied', 'accepted'}:
            hub.publish_commit(project_id)
        if result.get('receipt') is not None:
            receipt_obj = CommandReceipt.model_validate(result['receipt'])
            result['receipt'] = localized_receipt(request, receipt_obj).model_dump(mode='json')
        return result

    @router.post('/projects/{project_id}/storyboard/render-cut', tags=tags)
    async def render_storyboard_cut_route(
        project_id: UUID,
        value: StoryboardRenderCutRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        result = await run_in_threadpool(
            storyboard_service.render_drama_final_cut,
            project_id,
            timeline_item_id=value.timelineItemId,
            workflow_id=value.workflowId,
            aspect_ratio=value.aspectRatio,
            title=value.title,
            storyboard=value.storyboard,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if result.get('status') in {'applied', 'accepted'}:
            hub.publish_commit(project_id)
        if result.get('receipt') is not None:
            receipt_obj = CommandReceipt.model_validate(result['receipt'])
            result['receipt'] = localized_receipt(request, receipt_obj).model_dump(mode='json')
        return result

    @router.post('/projects/{project_id}/storyboard/unpack-clip', tags=tags)
    async def unpack_storyboard_clip_route(
        project_id: UUID,
        value: StoryboardUnpackClipRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        result = await run_in_threadpool(
            storyboard_service.unpack_workflow_clip,
            project_id,
            workflow_id=value.workflowId,
            clip_item_id=value.clipItemId,
            shot_key=value.shotKey,
            storyboard=value.storyboard,
            session=session,
            source='ui',
            operation_id=value.operationId,
            locale=req_locale,
        )
        if result.get('status') in {'applied', 'accepted'}:
            hub.publish_commit(project_id)
        if result.get('receipt') is not None:
            receipt_obj = CommandReceipt.model_validate(result['receipt'])
            result['receipt'] = localized_receipt(request, receipt_obj).model_dump(mode='json')
        return result

    return router


def storyboard_routes(
    projects,
    hub: ProjectEventHub,
    service: CreationStoryboardService | None = None,
    configs=None,
    availability=None,
) -> APIRouter:
    router = APIRouter(prefix='/api/creation', tags=['Short-drama storyboard'])
    return register_storyboard_routes(router, projects, hub, service=service, configs=configs, availability=availability)
