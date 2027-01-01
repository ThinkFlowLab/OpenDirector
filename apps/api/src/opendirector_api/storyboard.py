"""HTTP endpoints for short-drama storyboard drafting, preview, placement, and diff."""
import asyncio
import json
import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, model_validator
from starlette.concurrency import run_in_threadpool

from opendirector.application.creation.creation_storyboard import (
    CreationStoryboardService,
    StoryboardDraftRequest,
    StoryboardRebreakSegmentRequest,
)
from opendirector.domain.creation.contract_messages import contract_text
from opendirector.domain.creation.storyboard import (
    ShotChange,
    Storyboard,
    StoryboardMode,
    StoryboardRevision,
    storyboard_error,
)
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.projects import ProjectError
from opendirector_api.event_hub import ProjectEventHub
from opendirector_api.localization import localized_error, localized_receipt

logger = logging.getLogger(__name__)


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
            plan_keys = Storyboard.model_fields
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
            **value.draft_arguments(),
            session=session,
            source='ui',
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
            **value.draft_arguments(),
            session=session,
            source='ui',
            locale=req_locale,
        )
        if prepared.get('wroteTextAsset'):
            hub.publish_commit(project_id)

        async def event_lines():
            queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=64)
            consumer_closed = False

            async def produce():
                cancelled = False
                try:
                    async for ev in storyboard_service.stream_prepared_draft(prepared):
                        await queue.put(json.dumps(ev, ensure_ascii=False) + '\n')
                except asyncio.CancelledError:
                    cancelled = True
                    raise
                except ProjectError as exc:
                    err_code = exc.code or 'storyboard_llm_failed'
                    err_detail = localized_error(
                        request,
                        chinese=str(exc),
                        status=exc.status,
                        code=err_code,
                    )
                    if not consumer_closed:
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
                except Exception:
                    logger.exception('storyboard.draft_stream_failed')
                    err_code = 'storyboard_stream_failed'
                    err_detail = localized_error(
                        request,
                        chinese=contract_text(err_code),
                        status=500,
                        code=err_code,
                    )
                    if not consumer_closed:
                        await queue.put(
                            json.dumps(
                                {
                                    'type': 'error',
                                    'status': 500,
                                    'code': err_code,
                                    'detail': err_detail,
                                },
                                ensure_ascii=False,
                            )
                            + '\n'
                        )
                finally:
                    if not cancelled and not consumer_closed:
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
                consumer_closed = True
                if not producer.done():
                    producer.cancel()
                while not queue.empty():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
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

    @router.post('/projects/{project_id}/storyboard/rebreak-segment', tags=tags)
    async def rebreak_storyboard_segment_route(
        project_id: UUID,
        value: StoryboardRebreakSegmentRequest,
        request: Request,
        x_opendirector_session: UUID | None = Header(default=None),
    ):
        session = str(x_opendirector_session) if x_opendirector_session else None
        req_locale = request.headers.get('accept-language')
        return await run_in_threadpool(
            storyboard_service.rebreak_segment, project_id, value,
            session=session, locale=req_locale,
        )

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
