"""Build a retained shot breakdown from a pinned project video."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from functools import partial
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from uuid import uuid4, uuid5

from opendirector.application.creation_assets import CreationAssets
from opendirector.application.creation_canvas import CreationCanvas, asset_ref
from opendirector.application.shot_descriptions import InvalidShotDescription, describe_shot_frame, validate_frame_description_config
from opendirector.domain.creation.assets import Asset, AssetProvenance
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.editors import ShotFrameSuggestion
from opendirector.domain.generation import GenerationError, ProviderProtocolError
from opendirector.domain.projects import ProjectError
from opendirector.media.async_work import blocking
from opendirector.media.shot_detection import DEFAULT_MAX_DURATION_SECONDS, inspect_video_shots
from opendirector.ports.files import AssetFileWrite
from opendirector.ports.gateway import gateway

MAX_SHOTS = 48
MAX_DESCRIBED_SHOTS = 12


class CreationShots:
    def __init__(self, projects, model_configs):
        self.projects = projects
        self.model_configs = model_configs
        self.assets = CreationAssets(projects)
        self.analysis_slot = asyncio.Lock()
        self.suggestion_slot = asyncio.Lock()

    def get(self, project_id, asset_id):
        snapshot = self.projects.snapshot(project_id)
        return next((doc for doc in snapshot.editorDocuments
                     if doc.kind == 'shot_breakdown' and doc.data.source.assetId == asset_id), None)

    def _require_breakdown(self, project_id, asset_id):
        document = self.get(project_id, asset_id)
        if document is None:
            raise ProjectError('请先检测参考视频的镜头。', 404, code='shot_breakdown_missing')
        return document

    def _require_session(self, project_id, session):
        with self.projects.local.transaction() as db:
            self.projects._recover()
            project_path, _ = self.projects._find(db, project_id)
            self.projects._lease(db, project_id, project_path, session)

    def _inspect(self, project_id, asset_id, session, directory):
        self._require_session(project_id, session)
        asset = self.assets.get(project_id, asset_id)
        if asset.kind != 'video':
            raise ProjectError('仅支持工程内的视频素材。', code='shot_video_required')
        if asset.metadata.durationSeconds and asset.metadata.durationSeconds > DEFAULT_MAX_DURATION_SECONDS:
            raise ProjectError('分镜分析仅支持 120 秒以内的视频。', code='shot_video_duration')
        video = directory / 'source'
        stream, source = self.assets.open_media(project_id, asset_id)
        with stream, video.open('wb') as target:
            copyfileobj(stream, target)
        try:
            analysis = inspect_video_shots(video, directory)
        except (ImportError, RuntimeError, ValueError) as exc:
            if isinstance(exc, ImportError) or isinstance(exc.__cause__, ImportError):
                raise ProjectError('分镜分析需要可选依赖。请安装 opendirector[shot-analysis]。',
                                   503, code='shot_dependencies') from exc
            raise ProjectError('无法分析这段视频。请确认视频可解码且时长不超过 120 秒。',
                               code='shot_analysis_failed') from exc
        if source.fingerprint != 'sha256:' + analysis['source']['sha256']:
            raise ProjectError('视频内容已变化，请重新导入后分析。', 409, code='storage_unavailable')
        return source, analysis

    def _save_detection(self, project_id, source, analysis, directory, session):
        self._require_session(project_id, session)
        document_id = uuid5(source.id, 'reference-shot-breakdown')
        guard = self.assets.uploads.lock(project_id, document_id)
        try:
            guard.acquire()
        except TimeoutError as exc:
            raise ProjectError('正在保存这段参考视频的分镜。', 409, code='shot_analysis_busy') from exc
        try:
            slots = tuple(uuid5(document_id, f'staged-frame:{i}') for i in range(MAX_SHOTS))
            if not self.assets.uploads.discard_outputs(project_id, slots):
                raise ProjectError('分镜文件提交尚未恢复。', 409, code='storage_unavailable')
            saved = self.get(project_id, source.id)
            if saved is not None:
                return saved
            return self._publish_detection(project_id, source, analysis, directory, session, document_id, slots)
        finally:
            guard.release()

    def _publish_detection(self, project_id, source, analysis, directory, session, document_id, slots):
        source_ref = asset_ref(source)
        provenance = AssetProvenance(source='manual', sources=(source_ref,))
        existing = {asset.id: asset for asset in self.assets.list(project_id)}
        shots, images, writes, staged = [], [], [], []
        try:
            for index, shot in enumerate(analysis['shots']):
                frame = shot['representative']
                start, end = shot['startPts'], shot['endPts']
                frame_id = uuid5(document_id, f"{shot['id']}:{frame['pts']}")
                asset_id = gateway().upload_asset_id(project_id, uuid5(frame_id, 'tool-output'))
                path = directory / frame['path']
                image = existing.get(asset_id)
                if image is not None and (image.kind != 'image' or image.provenance != provenance
                                          or gateway().file_identity(path) != (image.fingerprint, image.metadata.size)):
                    asset_id, image = uuid4(), None
                if image is None:
                    handle = slots[index]
                    staged.append(handle)
                    name = f"{source.fingerprint[7:15]}-{path.name}"
                    upload = self.assets.stage_output(project_id, handle, name, path, expected_kind='image')
                    image = Asset(id=asset_id, projectId=project_id, name=name, kind='image', path=f'assets/{asset_id}',
                                  fingerprint=upload.fingerprint, metadata=upload.metadata, provenance=provenance)
                    images.append(image)
                    writes.append(AssetFileWrite(assetId=asset_id, uploadHandle=handle,
                                                 fingerprint=image.fingerprint, size=image.metadata.size))
                else:
                    self.assets.reference_available(project_id, image.id)
                shots.append(dict(id=shot['id'], measured=dict(startPts=start, endPts=end,
                    representativePts=frame['pts'], representative=asset_ref(image)),
                    edit=dict(startPts=start, endPts=end, description='')))
            video = analysis['source']
            command = parse_command(dict(commandId=uuid4(), projectId=project_id, type='editor.create',
                payload=dict(document=dict(id=document_id, projectId=project_id, kind='shot_breakdown',
                    data=dict(source=source_ref, timeBase=video['timeBase'], originPts=video['originPts'],
                              durationPts=shots[-1]['measured']['endPts'], shots=shots)))))

            def publish(before):
                with_frames = before.model_copy(update={'assets': (*before.assets, *images)})
                return CreationCanvas(self.projects).apply(with_frames, command, detected_shot_document_id=document_id)

            receipt = self.projects.commit(command, publish, session=session, files=tuple(writes))
            if receipt.status == 'applied':
                staged.clear()
            saved = self.get(project_id, source.id)
            if saved is not None:
                return saved
            code = receipt.issues[0].code if receipt.issues else 'operation_rejected'
            raise ProjectError('保存分镜失败，请重新打开工程后再试。', 409, code=code)
        finally:
            if staged:
                self.assets.uploads.discard_outputs(project_id, staged)

    @asynccontextmanager
    async def _available(self, slot):
        if slot.locked():
            raise ProjectError('正在分析另一段参考视频，请稍后重试。', 409, code='shot_analysis_busy')
        async with slot:
            yield

    def _model(self, model_config_id):
        config = self.model_configs.agent(str(model_config_id))
        try:
            validate_frame_description_config(config)
        except ValueError as exc:
            raise ProjectError('请选择支持图片输入的对话模型。', code='shot_model_required') from exc
        return config

    async def create(self, project_id, asset_id, session, *, model_config_id=None, language='en-US'):
        async with AsyncExitStack() as suggestions:
            async with self._available(self.analysis_slot):
                saved = await asyncio.to_thread(self.get, project_id, asset_id)
                if saved is not None:
                    return saved, None
                config = await asyncio.to_thread(self._model, model_config_id) if model_config_id is not None else None
                if config is not None:
                    await suggestions.enter_async_context(self._available(self.suggestion_slot))
                with TemporaryDirectory(prefix='opendirector-shots-') as temporary:
                    directory = Path(temporary)
                    source, analysis = await blocking(self._inspect, project_id, asset_id, session, directory)
                    if len(analysis['shots']) > MAX_SHOTS:
                        raise ProjectError('切镜超过 48 个。请截取较短的参考片段再试。', code='shot_count_limit')
                    saved = await blocking(self._save_detection, project_id, source, analysis, directory, session)
            return (saved, None) if config is None else await self._describe_missing(saved, config, session, language)

    async def fill_missing(self, project_id, asset_id, session, *, model_config_id, language):
        async with self._available(self.suggestion_slot):
            await asyncio.to_thread(self._require_session, project_id, session)
            saved = await asyncio.to_thread(self._require_breakdown, project_id, asset_id)
            if all(shot.frameSuggestion is not None for shot in saved.data.shots):
                return saved, None
            config = await asyncio.to_thread(self._model, model_config_id)
            return await self._describe_missing(saved, config, session, language)

    def _read_frame(self, document, shot, session):
        self._require_session(document.projectId, session)
        measured = shot.measured
        stream, asset = self.assets.open_media(document.projectId, measured.representative.assetId)
        with stream:
            if asset.fingerprint != measured.representative.fingerprint:
                raise ProjectError('代表帧内容已变化。', 409, code='storage_unavailable')
            frame = stream.read()
        reference = dict(id=shot.id, startPts=measured.startPts, endPts=measured.endPts, timeBase=document.data.timeBase,
                         representative=dict(path=asset.name, pts=measured.representativePts, timeBase=document.data.timeBase))
        return reference, frame

    def _record_suggestion(self, document, shot, suggestion, session):
        canvas = CreationCanvas(self.projects)
        for _ in range(3):
            current = self._require_breakdown(document.projectId, document.data.source.assetId)
            if current.id != document.id or current.data.source != document.data.source:
                break
            target = next((entry for entry in current.data.shots if entry.id == shot.id), None)
            if target is None or target.measured != shot.measured:
                break
            if target.frameSuggestion is not None:
                return current
            updated = target.model_copy(update={'frameSuggestion': suggestion})
            shots = tuple(updated if entry.id == shot.id else entry for entry in current.data.shots)
            revised = current.model_copy(update={'data': current.data.model_copy(update={'shots': shots})})
            command = parse_command(dict(commandId=uuid4(), projectId=current.projectId, type='editor.save',
                expectedVersions=[dict(objectType='editor_document', id=current.id, revision=current.revision)],
                payload=dict(document=revised)))
            apply = partial(canvas.apply, command=command, generated_suggestions={shot.id: suggestion})
            receipt = self.projects.commit(command, apply, session=session)
            if receipt.status == 'applied':
                return self._require_breakdown(current.projectId, current.data.source.assetId)
            issue = receipt.issues[0]
            if issue.code != 'revision_conflict':
                raise ProjectError(issue.message, 409, code=issue.code)
        raise ProjectError('分镜已变化，请重新加载后继续。', 409, code='revision_conflict')

    async def _describe_missing(self, document, config, session, language):
        dispatched = False
        try:
            for _ in range(MAX_DESCRIBED_SHOTS):
                shot = next((entry for entry in document.data.shots if entry.frameSuggestion is None), None)
                if shot is None:
                    break
                reference, frame = await asyncio.to_thread(self._read_frame, document, shot, session)
                dispatched = True
                try:
                    row = await describe_shot_frame(config, reference, frame, language=language)
                except (ProjectError, ValueError) as exc:
                    if isinstance(exc, (InvalidShotDescription, ProviderProtocolError)):
                        reason = 'invalid_response'
                    elif isinstance(exc, GenerationError) and exc.details.category == 'rate_limit':
                        reason = 'rate_limited'
                    else:
                        reason = 'model_error'
                    saved = await asyncio.to_thread(self._require_breakdown, document.projectId, document.data.source.assetId)
                    return saved, reason
                suggestion = ShotFrameSuggestion(modelId=row['model']['modelId'], **row['description'])
                document = await blocking(self._record_suggestion, document, shot, suggestion, session)
            return document, None
        except ProjectError as exc:
            if exc.code != 'session_expired' or not dispatched:
                raise
            raise ProjectError('模型请求已发出，但工程会话已过期。重新打开工程后可继续补全缺失建议。',
                               409, code='shot_suggestions_interrupted') from exc
