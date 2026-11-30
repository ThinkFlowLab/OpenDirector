"""Build a retained shot breakdown from a pinned project video."""
import asyncio
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from uuid import uuid5

from opendirector.application.creation_assets import CreationAssets
from opendirector.application.creation_canvas import asset_ref
from opendirector.application.creation_tool_assets import CreationToolAssets
from opendirector.application.shot_descriptions import describe_shot_frame, validate_frame_description_config
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.projects import ProjectError
from opendirector.media.async_work import blocking
from opendirector.media.shot_detection import DEFAULT_MAX_DURATION_SECONDS, inspect_video_shots

MAX_SHOTS = 48
MAX_DESCRIBED_SHOTS = 12


class CreationShots:
    def __init__(self, projects, model_configs):
        self.projects = projects
        self.model_configs = model_configs
        self.assets = CreationAssets(projects)
        self.outputs = CreationToolAssets(projects)
        self.analysis_slot = asyncio.Lock()

    def get(self, project_id, asset_id):
        snapshot = self.projects.snapshot(project_id)
        return next((doc for doc in snapshot.editorDocuments
                     if doc.kind == 'shot_breakdown' and doc.data.source.assetId == asset_id), None)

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

    def _save(self, project_id, source, analysis, descriptions, directory, session):
        self._require_session(project_id, session)
        document_id = uuid5(source.id, 'reference-shot-breakdown')
        source_ref = asset_ref(source)
        shots = []
        for shot, suggestion in zip(analysis['shots'], descriptions, strict=True):
            frame = shot['representative']
            start, end = shot['startPts'], shot['endPts']
            frame_id = uuid5(document_id, f"{shot['id']}:{frame['pts']}")
            path = directory / frame['path']
            imported = self.outputs.import_file(project_id, frame_id, f"{source.fingerprint[7:15]}-{path.name}",
                                                path.read_bytes(), session, sources=(source_ref,))
            image = self.assets.get(project_id, imported['id'])
            shots.append(dict(id=shot['id'], measured=dict(startPts=start, endPts=end,
                representativePts=frame['pts'], representative=asset_ref(image)),
                frameSuggestion=suggestion, edit=dict(startPts=start, endPts=end, description='')))
        video = analysis['source']
        command = parse_command(dict(commandId=uuid5(document_id, 'create'), projectId=project_id,
            type='editor.create', payload=dict(document=dict(id=document_id, projectId=project_id,
                kind='shot_breakdown', data=dict(source=source_ref, timeBase=video['timeBase'],
                    originPts=video['originPts'], durationPts=shots[-1]['measured']['endPts'], shots=shots)))))
        receipt = self.projects.execute(command, session=session)
        if receipt.status != 'applied':
            code = receipt.issues[0].code if receipt.issues else 'operation_rejected'
            raise ProjectError('保存分镜失败，请重新打开工程后再试。', 409, code=code)
        return self.get(project_id, source.id)

    async def create(self, project_id, asset_id, session, *, model_config_id=None, language='en-US'):
        if self.analysis_slot.locked():
            raise ProjectError('正在分析另一段参考视频，请稍后重试。', 409, code='shot_analysis_busy')
        async with self.analysis_slot:
            saved = await asyncio.to_thread(self.get, project_id, asset_id)
            if saved is not None:
                return saved
            config = None
            if model_config_id is not None:
                config = await asyncio.to_thread(self.model_configs.agent, str(model_config_id))
                try:
                    validate_frame_description_config(config)
                except ValueError as exc:
                    raise ProjectError('请选择支持图片输入的对话模型。', code='shot_model_required') from exc
            with TemporaryDirectory(prefix='opendirector-shots-') as temporary:
                directory = Path(temporary)
                source, analysis = await blocking(self._inspect, project_id, asset_id, session, directory)
                if len(analysis['shots']) > MAX_SHOTS:
                    raise ProjectError('切镜超过 48 个。请截取较短的参考片段再试。', code='shot_count_limit')
                descriptions = [None] * len(analysis['shots'])
                if config is not None:
                    if len(descriptions) > MAX_DESCRIBED_SHOTS:
                        raise ProjectError('单次最多描述 12 个镜头。可先仅检测切镜。',
                                           code='shot_model_limit')
                    for index, shot in enumerate(analysis['shots']):
                        frame = (directory / shot['representative']['path']).read_bytes()
                        try:
                            row = await describe_shot_frame(config, shot, frame, language=language)
                        except (ProjectError, ValueError):
                            break
                        descriptions[index] = dict(modelId=row['model']['modelId'], **row['description'])
                return await blocking(self._save, project_id, source, analysis, descriptions, directory, session)
