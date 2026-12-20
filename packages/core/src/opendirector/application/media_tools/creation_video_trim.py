"""Render a planned source range and commit it through shared media publication."""
from shutil import copyfileobj
from uuid import uuid4, uuid5

from filelock import FileLock, Timeout

from opendirector.domain.creation.canvas import VideoCanvasItem
from opendirector.domain.creation.editors import MediaEditData, MediaEditDocument
from opendirector.domain.creation.validation import ContractError, validate_command
from opendirector.domain.projects import ProjectError
from opendirector.media.processing import Workspace, trim
from opendirector.ports.gateway import gateway
from ..creation.creation_canvas import CreationCanvas
from ..creation.creation_media_publication import media_edit_source, publish_staged_video


class CreationVideoTrim:
    def __init__(self, projects):
        self.projects = projects
        self.canvas = CreationCanvas(projects)
        self.assets = self.canvas.assets

    def execute(self, command, *, session=None, source='ui'):
        lock = gateway().child(self.projects.state_dir, f'video-trim-{command.projectId}-{command.commandId}.lock')
        try:
            with FileLock(lock, timeout=0):
                replay = self.projects.replay(command)
                if replay is not None:
                    return replay
                return self._execute(command, session, source)
        except Timeout as error:
            raise ProjectError('此视频裁切正在进行，请等待结果。', 409) from error

    def _execute(self, command, session, source):
        project_id, request = command.projectId, command.payload
        if source in {'ui', 'agent'}:
            self.projects.verify_session(project_id, session)
        snapshot = self.projects.snapshot(project_id)
        try:
            validate_command(command, snapshot)
            self.canvas._editable(snapshot.model_dump(mode='json'), request.sourceItemId)
            item = next(item for item in snapshot.canvasItems if item.id == request.sourceItemId)
            if not isinstance(item, VideoCanvasItem):
                raise ContractError('invalid_input', '视频裁切需要视频来源节点。', item.id)
            actual = media_edit_source(snapshot, item, request.source)
            if actual.metadata.durationSeconds is None or request.endSeconds > actual.metadata.durationSeconds:
                raise ContractError('invalid_input', '裁切结束时间超出来源视频时长。', item.id)
        except ContractError as error:
            def reject(_):
                raise error
            return self.projects.commit(command, reject, session=session, source=source)

        name = gateway().asset_name(request.name)
        handle = uuid4()
        with Workspace() as workspace:
            raw, output = workspace.path / 'source', workspace.path / 'trim.mp4'
            stream, _ = self.assets.open_media(project_id, actual.id, snapshot=snapshot)
            with stream, raw.open('wb') as target:
                copyfileobj(stream, target)
            trim(raw, request.endSeconds - request.startSeconds, output, start=request.startSeconds)
            upload = self.assets.stage_output(project_id, handle, name, output, expected_kind='video')

        document = MediaEditDocument(id=uuid5(command.commandId, 'editor'), projectId=project_id, kind='media_edit',
            data=MediaEditData(tool='video-trim', sourceItems=(request.sourceItemId,), sources=(request.source,),
                parameters={'startSeconds': request.startSeconds, 'endSeconds': request.endSeconds}))
        return publish_staged_video(self.canvas, command, request.sourceItemId, name, handle, upload,
            session=session, source=source, document=document, source_asset=request.source)
