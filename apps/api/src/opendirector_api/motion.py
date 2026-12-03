"""HTTP routes for Web Motion Director chat, skills, and Headless Chrome + FFmpeg MP4 rendering."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from opendirector.application.creation_assets import CreationAssets
from opendirector.application.motion_director_agent import stream_motion_director_chat
from opendirector.application.motion_generation import MotionGeneration
from opendirector.application.motion_skills import motion_skills_directory_hint, public_motion_skills
from opendirector.application.motion_web_render import (
    inspect_web_motion_frames,
    motion_web_render_manager,
    resolve_bundled_static_file,
)
from opendirector.domain.creation.assets import UploadInfo
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.ports.files import CHUNK_BYTES
from opendirector_api.localization import localized_error, localized_error_for_language

logger = logging.getLogger(__name__)

_RASTER_IMAGE_DATA_URL_RE = re.compile(
    r"^data:image/(?:png|jpe?g|webp|gif);base64,[A-Za-z0-9+/=\s]+$",
    re.I,
)


def _normalize_optional_data_url(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _is_loopback_base_url(base_url: str) -> bool:
    parts = urlsplit(str(base_url or "").strip())
    return parts.scheme.lower() == "http" and (parts.hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}


class MotionTextInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    title: str = Field(default="", max_length=255)
    content: str = Field(default="", max_length=64000)


class MotionImageInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    id: str = Field(default="", max_length=120)
    assetId: str | None = Field(default=None, max_length=64)
    mimeType: str | None = Field(default=None, max_length=128)
    title: str = Field(default="", max_length=255)
    width: int | None = Field(default=None, ge=1, le=16384)
    height: int | None = Field(default=None, ge=1, le=16384)
    src: str | None = Field(default=None, max_length=8_000_000)
    dataUrl: str | None = Field(default=None, max_length=3_000_000)

    @field_validator("dataUrl")
    @classmethod
    def _clean_data_url(cls, value: str | None) -> str | None:
        return _normalize_optional_data_url(value)


class MotionVideoInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    id: str = Field(default="", max_length=120)
    assetId: str | None = Field(default=None, max_length=64)
    mimeType: str | None = Field(default=None, max_length=128)
    title: str = Field(default="", max_length=255)
    width: int | None = Field(default=None, ge=1, le=16384)
    height: int | None = Field(default=None, ge=1, le=16384)
    durationSeconds: float | None = Field(default=None, gt=0, le=3600)
    src: str | None = Field(default=None, max_length=8_000_000)
    dataUrl: str | None = Field(default=None, max_length=3_000_000)

    @field_validator("dataUrl")
    @classmethod
    def _clean_data_url(cls, value: str | None) -> str | None:
        return _normalize_optional_data_url(value)


class MotionChatMessage(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=32000)


class MotionReferenceAttachment(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    name: str | None = Field(default=None, max_length=120)
    imageDataUrl: str = Field(max_length=3_000_000)
    svgSource: str | None = Field(default=None, max_length=250_000)

    @field_validator("imageDataUrl")
    @classmethod
    def _validate_image_data_url(cls, value: str) -> str:
        cleaned = _normalize_optional_data_url(value)
        if cleaned is None or not _RASTER_IMAGE_DATA_URL_RE.match(cleaned):
            raise ValueError("imageDataUrl must be a valid PNG, JPEG, WebP, or GIF base64 data URL")
        return cleaned

    @field_validator("svgSource")
    @classmethod
    def _validate_svg_source(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if "<svg" not in cleaned.lower():
            raise ValueError("svgSource must be a valid SVG document")
        return cleaned


class MotionChatRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    projectId: str | None = Field(default=None, max_length=64)
    messages: list[MotionChatMessage] = Field(min_length=1, max_length=100)
    modelId: str | None = Field(default=None, max_length=128)
    thinking: Literal["auto", "off", "low", "medium", "high"] = Field(default="auto")
    language: Literal["zh-CN", "en-US"] = Field(default="zh-CN")
    width: int = Field(default=1920, ge=128, le=3840)
    height: int = Field(default=1080, ge=128, le=2160)
    fps: int = Field(default=30, ge=1, le=60)
    duration: float = Field(default=8.0, ge=1.0, le=300.0)
    currentWeb: dict[str, Any] | None = Field(default=None)
    selectedElementIds: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list, max_length=24)
    scriptError: str | None = Field(default=None, max_length=1000)
    skills: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=6)
    pinnedSkills: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=6)
    texts: list[MotionTextInput] = Field(default_factory=list, max_length=16)
    images: list[MotionImageInput] = Field(default_factory=list, max_length=8)
    videos: list[MotionVideoInput] = Field(default_factory=list, max_length=8)
    audioTitles: list[Annotated[str, Field(max_length=255)]] = Field(default_factory=list, max_length=8)
    referenceImages: list[MotionReferenceAttachment] = Field(default_factory=list, max_length=6)
    styleApplyLayout: bool = Field(default=True)
    styleDirective: str | None = Field(default=None, max_length=12000)


class MotionWebRenderMediaInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    id: str = Field(default="", max_length=120)
    assetId: str | None = Field(default=None, max_length=64)
    mimeType: str | None = Field(default=None, max_length=128)
    kind: Literal["image", "video", "audio"]
    title: str = Field(default="", max_length=255)
    src: str = Field(default="", max_length=8_000_000)


class MotionWebRenderRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    projectId: str | None = Field(default=None, max_length=64)
    web: dict[str, Any]
    width: int = Field(default=1920, ge=128, le=3840)
    height: int = Field(default=1080, ge=128, le=2160)
    fps: int = Field(default=30, ge=1, le=60)
    duration: float = Field(default=8.0, ge=0.5, le=300.0)
    mediaBindings: list[MotionWebRenderMediaInput] = Field(default_factory=list, max_length=24)
    audioVolume: float = Field(default=1.0, ge=0.0, le=2.0)
    videoAudioVolume: float = Field(default=1.0, ge=0.0, le=2.0)


class MotionStageUploadRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    projectId: UUID
    handle: UUID
    name: str = Field(min_length=1, max_length=255)


class MotionInspectFramesRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    projectId: str | None = Field(default=None, max_length=64)
    web: dict[str, Any]
    width: int = Field(default=1920, ge=128, le=3840)
    height: int = Field(default=1080, ge=128, le=2160)
    fps: int = Field(default=30, ge=1, le=60)
    duration: float = Field(default=8.0, ge=0.5, le=300.0)
    clipId: str | None = Field(default=None, max_length=100)
    targets: list[Annotated[str, Field(max_length=160)]] = Field(default_factory=list, max_length=8)
    times: list[Annotated[float, Field(ge=0.0, le=300.0)]] = Field(default_factory=list, max_length=8)
    frameIndices: list[Annotated[int, Field(ge=0, le=18000)]] = Field(default_factory=list, max_length=8)
    includeImage: bool = Field(default=False)
    mode: Literal["overview", "range", "seam", "mobile"] | None = Field(default=None)
    range: list[Annotated[float, Field(ge=0.0, le=300.0)]] | None = Field(default=None, min_length=2, max_length=2)
    count: int | None = Field(default=None, ge=2, le=8)
    seamAt: float | None = Field(default=None, ge=0.0, le=300.0)
    mobilePreview: bool = Field(default=False)
    mediaBindings: list[MotionWebRenderMediaInput] = Field(default_factory=list, max_length=24)


def motion_routes(
    motion_generation: MotionGeneration,
    projects: CreationProjects | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/creation/motion", tags=["motion"])
    _assets_cache: list[CreationAssets | None] = [CreationAssets(projects) if projects is not None else None]
    _assets_lock = threading.Lock()

    def _get_creation_assets() -> CreationAssets | None:
        if _assets_cache[0] is not None:
            return _assets_cache[0]
        configs = getattr(motion_generation, "model_configs", None) or getattr(motion_generation, "configs", None)
        repo = getattr(configs, "repository", None)
        if repo is None:
            cfg_dir = getattr(configs, "directory", None)
            if cfg_dir is not None:
                repo = cfg_dir.parent
        if repo is None:
            return None
        with _assets_lock:
            if _assets_cache[0] is None:
                try:
                    _assets_cache[0] = CreationAssets(CreationProjects(LocalProjects(repo)))
                except Exception:
                    return None
        return _assets_cache[0]

    @router.get("/skills")
    async def list_motion_skills():
        return {
            "skills": public_motion_skills(),
            "skillsDir": motion_skills_directory_hint(),
        }

    @router.post("/chat")
    async def chat_motion_director(body: MotionChatRequest, request: Request):
        base_url = str(request.base_url).rstrip("/")
        extra_headers = {"X-OpenDirector-Request": "1"}
        desktop_token = request.headers.get("x-opendirector-desktop")
        if desktop_token:
            extra_headers["X-OpenDirector-Desktop"] = desktop_token
        assets_svc = _get_creation_assets() if body.projectId else None

        async def event_stream():
            try:
                async for event in stream_motion_director_chat(
                    motion_generation,
                    messages=[m.model_dump() for m in body.messages],
                    model_id=body.modelId,
                    thinking=body.thinking,
                    language=body.language,
                    width=body.width,
                    height=body.height,
                    fps=body.fps,
                    duration=body.duration,
                    current_web=body.currentWeb,
                    selected_element_ids=body.selectedElementIds,
                    script_error=body.scriptError,
                    pinned_skills=list(dict.fromkeys([*body.skills, *body.pinnedSkills])),
                    texts=[item.model_dump() for item in body.texts],
                    images=[item.model_dump() for item in body.images],
                    videos=[item.model_dump() for item in body.videos],
                    audio_titles=body.audioTitles,
                    reference_images=[item.model_dump() for item in body.referenceImages],
                    style_apply_layout=body.styleApplyLayout,
                    style_directive=body.styleDirective,
                    render_base_url=base_url if _is_loopback_base_url(base_url) else None,
                    render_headers=extra_headers,
                    project_id=body.projectId,
                    assets_service=assets_svc,
                ):
                    if await request.is_disconnected():
                        break
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            except asyncio.CancelledError:
                raise
            except ProjectError as exc:
                lang_pref = request.headers.get("accept-language") or body.language
                err_code = exc.code or "operation_rejected"
                chinese_msg = str(exc)
                if err_code == "chat_output_length_limit":
                    err_code = "motion_output_length_limit"
                    chinese_msg = "本次生成的动效代码超过模型单次输出长度上限而被截断。建议将左下角「思考强度」调低或关闭，或分步生成。"
                elif err_code == "chat_thinking_length_limit":
                    err_code = "motion_thinking_length_limit"
                    chinese_msg = "模型思考过程耗尽了单次输出上限，未能输出动效代码。请将左下角「思考强度」调为「关闭」或「低」后重试。"
                err_msg = localized_error_for_language(lang_pref, chinese=chinese_msg, status=exc.status, code=err_code)
                yield f"data: {json.dumps({'type': 'error', 'message': err_msg}, ensure_ascii=False)}\n\n"
            except Exception:
                lang_pref = request.headers.get("accept-language") or body.language
                err_msg = localized_error_for_language(
                    lang_pref,
                    chinese="AI 动效导演对话失败，请稍后重试。",
                    status=500,
                    code="motion_chat_failed",
                )
                yield f"data: {json.dumps({'type': 'error', 'message': err_msg}, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.post("/inspect-frames")
    async def inspect_motion_frames(body: MotionInspectFramesRequest, request: Request):
        base_url = str(request.base_url).rstrip("/")
        extra_headers = {"X-OpenDirector-Request": "1"}
        desktop_token = request.headers.get("x-opendirector-desktop")
        if desktop_token:
            extra_headers["X-OpenDirector-Desktop"] = desktop_token
        visual_bindings = [m.model_dump() for m in body.mediaBindings if m.kind in {"image", "video"}]
        assets_svc = _get_creation_assets() if body.projectId else None
        cancel_ev = threading.Event()
        try:
            result = await asyncio.to_thread(
                inspect_web_motion_frames,
                web=body.web,
                width=body.width,
                height=body.height,
                fps=body.fps,
                duration=body.duration,
                clip_id=body.clipId,
                targets=body.targets or None,
                times=body.times or None,
                frame_indices=body.frameIndices or None,
                include_image=body.includeImage,
                mode=body.mode,
                time_range=body.range,
                count=body.count,
                seam_at=body.seamAt,
                mobile_preview=body.mobilePreview,
                media_bindings=visual_bindings,
                base_url=base_url if _is_loopback_base_url(base_url) else None,
                extra_headers=extra_headers,
                project_id=body.projectId,
                assets_service=assets_svc,
                cancel_event=cancel_ev,
            )
            if isinstance(result, dict) and result.get("ok") is False:
                out = dict(result)
                err_code = str(out.get("errorCode") or out.get("code") or "motion_inspect_failed")
                err_status = 400 if err_code == "invalid_input" else 500
                out["errorCode"] = err_code
                out["error"] = localized_error(
                    request,
                    chinese=str(out.get("error") or "动效帧检查失败，请稍后重试。"),
                    status=err_status,
                    code=err_code,
                )
                return out
            return result
        except asyncio.CancelledError:
            cancel_ev.set()
            raise
        except ProjectError as exc:
            err_code = exc.code or "motion_inspect_failed"
            return {
                "ok": False,
                "errorCode": err_code,
                "error": localized_error(request, chinese=str(exc), status=exc.status, code=err_code),
            }
        except Exception:
            logger.exception("motion_api.inspect_frames_failed")
            return {
                "ok": False,
                "errorCode": "motion_inspect_failed",
                "error": localized_error(
                    request,
                    chinese="动效帧检查失败，请稍后重试。",
                    status=500,
                    code="motion_inspect_failed",
                ),
            }

    @router.get("/render-assets/three.min.js")
    async def get_motion_render_three():
        path = await run_in_threadpool(resolve_bundled_static_file, "assets/motion-templates/three.min.js")
        if path is None:
            return Response(status_code=404, content="Not found")
        return FileResponse(
            path=str(path),
            media_type="application/javascript",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @router.get("/render-page/{token}")
    async def get_motion_render_page(token: str):
        html = motion_web_render_manager.get_page(token)
        if html is None:
            return Response(status_code=404, content="Not found")
        return HTMLResponse(content=html)

    @router.post("/render-jobs")
    async def start_motion_render_job(body: MotionWebRenderRequest, request: Request):
        base_url = str(request.base_url).rstrip("/")
        extra_headers = {"X-OpenDirector-Request": "1"}
        desktop_token = request.headers.get("x-opendirector-desktop")
        if desktop_token:
            extra_headers["X-OpenDirector-Desktop"] = desktop_token
        visual_bindings = [m.model_dump() for m in body.mediaBindings if m.kind in {"image", "video"}]
        audio_sources = [m.model_dump() for m in body.mediaBindings if m.kind in {"audio", "video"}]
        assets_svc = _get_creation_assets() if body.projectId else None
        return await run_in_threadpool(
            lambda: motion_web_render_manager.start_job(
                web=body.web,
                width=body.width,
                height=body.height,
                fps=body.fps,
                duration=body.duration,
                media_bindings=visual_bindings,
                audio_sources=audio_sources,
                audio_volume=body.audioVolume,
                video_audio_volume=body.videoAudioVolume,
                base_url=base_url if _is_loopback_base_url(base_url) else None,
                extra_headers=extra_headers,
                project_id=body.projectId,
                assets_service=assets_svc,
            )
        )

    @router.get("/render-jobs/{job_id}")
    async def get_motion_render_job(job_id: str, request: Request):
        status = dict(motion_web_render_manager.get_status(job_id))
        if status.get("status") == "failed" and status.get("error"):
            status["error"] = localized_error(
                request,
                chinese=str(status["error"]),
                status=500,
                code=str(status.get("errorCode") or "motion_render_failed"),
            )
        return status

    @router.get("/render-jobs/{job_id}/video")
    async def download_motion_render_video(job_id: str):
        out_path = motion_web_render_manager.get_video_path(job_id)
        return FileResponse(
            path=str(out_path),
            media_type="video/mp4",
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/render-jobs/{job_id}/stage-upload", response_model=UploadInfo)
    async def stage_motion_render_upload(
        job_id: str,
        body: MotionStageUploadRequest,
        x_opendirector_session: UUID = Header(),
    ):
        """Stage a finished local MP4 directly from disk into project uploads (zero renderer RAM / base64)."""
        out_path = motion_web_render_manager.get_video_path(
            job_id,
            expected_project_id=str(body.projectId),
        )
        assets_svc = _get_creation_assets()
        if assets_svc is None:
            raise ProjectError("项目存储服务不可用，请稍后重试。", status=503, code="storage_unavailable")

        def _stage() -> UploadInfo:
            session_str = str(x_opendirector_session)
            try:
                existing = assets_svc.uploads.info(body.projectId, body.handle, session_str)
                if existing.status in {"ready", "registered"}:
                    return existing
            except Exception:
                pass
            writer = assets_svc.uploads.begin(
                body.projectId,
                body.handle,
                session_str,
                body.name,
                expected_kind="video",
            )
            try:
                with out_path.open("rb") as stream:
                    while chunk := stream.read(CHUNK_BYTES):
                        writer.write(chunk)
                return writer.finish()
            finally:
                writer.abort()

        return await run_in_threadpool(_stage)

    @router.delete("/render-jobs/{job_id}")
    async def cancel_motion_render_job(job_id: str):
        await run_in_threadpool(motion_web_render_manager.cancel_job, job_id)
        return {"ok": True}

    return router
