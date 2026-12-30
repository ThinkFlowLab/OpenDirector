import base64
import json
import logging
import os
from shutil import copyfileobj
import time
from uuid import uuid4, uuid5

from filelock import FileLock, Timeout

from opendirector.domain.creation.contract_messages import contract_text
from opendirector.domain.creation.director_output import DirectorOutputPlan
from opendirector.domain.creation.validation import ContractError, validate_command
from opendirector.domain.projects import ProjectError
from opendirector.installation import web_root
from opendirector.media.processing import Workspace
from opendirector.ports.gateway import gateway
from .creation.creation_canvas import CreationCanvas
from .creation.creation_media_publication import publish_staged_video
from .motion.motion_web_render import _ChromePipeSession, find_chrome_binary


def _render(workspace, stage, files, output, simplify_people):
    bundle = (web_root() / 'assets/director-render.js').read_text(encoding='utf-8')
    page = workspace.write('stage.html', b"""<!doctype html><meta charset="utf-8">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src blob: data:; connect-src blob: data:; worker-src blob:">
        <input type="file" multiple>""")
    chrome = _ChromePipeSession(find_chrome_binary(), 1280, 720,
        software_webgl=os.getenv("OPENDIRECTOR_DIRECTOR_SWIFTSHADER") == "1")

    def send(method, **params):
        return chrome.send(method, params, chrome.session_id)

    def evaluate(expression):
        response = send('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
        if 'exceptionDetails' in response:
            raise RuntimeError(response.get('result', {}).get('description', 'Director render failed'))
        return response['result'].get('value')

    try:
        chrome.start()
        send('Page.navigate', url=page.as_uri())
        deadline = time.monotonic() + 15
        while not evaluate("!!document.querySelector('input')"):
            if time.monotonic() >= deadline:
                raise TimeoutError
            time.sleep(.05)
        if files:
            root = send('DOM.getDocument')['root']['nodeId']
            node = send('DOM.querySelector', nodeId=root, selector='input')['nodeId']
            send('DOM.setFileInputFiles', nodeId=node, files=files)
        evaluate(bundle + '\nvoid 0')
        data = json.dumps(stage.model_dump(mode='json'))
        evaluate(f'void DirectorRender.start({data}, {json.dumps(simplify_people)})')
        deadline = time.monotonic() + 600
        while not (result := evaluate('DirectorRender.status()')):
            if time.monotonic() >= deadline:
                raise TimeoutError
            time.sleep(.15)
        if 'error' in result:
            raise RuntimeError(result['error'])
        with output.open('wb') as target:
            for start in range(0, result['size'], 1024 * 1024):
                chunk = evaluate(f'DirectorRender.chunk({start}, {start + 1024 * 1024})')
                target.write(base64.b64decode(chunk, validate=True))
        return DirectorOutputPlan.model_validate(result['plan'])
    finally:
        chrome.close()


def render_director(projects, command, *, session, source, provenance=None):
    pid = command.projectId
    lock = gateway().child(projects.state_dir, f'director-render-{pid}-{command.commandId}.lock')
    try:
        with FileLock(lock, timeout=0):
            replay = projects.replay(command)
            if replay is not None:
                return replay
            if source in {'ui', 'agent'}:
                with projects.local.transaction() as db:
                    path, _ = projects._find(db, pid)
                    projects._lease(db, pid, path, session)
            try:
                return _publish(projects, command, session, source, provenance)
            except ContractError as error:
                def reject(_):
                    raise error
                return projects.commit(command, reject, session=session, source=source)
    except Timeout as error:
        raise ProjectError(contract_text('director_render_busy'), 409, code='director_render_busy') from error


def _publish(projects, command, session, source, provenance):
    pid, request = command.projectId, command.payload
    snapshot = projects.snapshot(pid)
    validate_command(command, snapshot)
    canvas = CreationCanvas(projects)
    item = canvas._editable(snapshot.model_dump(mode='json'), request.itemId)
    original = next(doc for doc in snapshot.editorDocuments if doc.id == request.documentId)
    if (original.kind != 'director' or item['kind'] != 'external' or item['binding']['role'] != 'editor'
            or item['binding']['objectRef']['id'] != str(original.id)):
        raise ContractError('invalid_input', contract_text('director_render_binding'), request.itemId)
    stage = original.data
    handle = uuid4()
    try:
        name = gateway().asset_name((item['title'].strip() or str(item['id']))[:251] + '.mp4')
    except ProjectError:
        name = f'{request.itemId}.mp4'
    with Workspace() as workspace:
        files = {}
        for ref in [stage.environment.backgroundAsset, *(obj.asset for obj in stage.objects)]:
            if ref is None or ref.assetId in files:
                continue
            asset = canvas.assets._reference(snapshot, ref)
            stream, _ = canvas.assets.open_media(pid, asset.id, snapshot=snapshot)
            path = workspace.path / str(asset.id)
            with stream, path.open('wb') as target:
                copyfileobj(stream, target)
            files[asset.id] = str(path)
        output = workspace.path / 'stage.mp4'
        try:
            plan = _render(workspace, stage, list(files.values()), output, request.simplifyPeople)
        except (RuntimeError, OSError, ValueError, ProjectError, KeyError) as error:
            logging.getLogger(__name__).exception('Director render failed')
            raise ContractError('director_render_failed', contract_text('director_render_failed'), original.id) from error
        upload = canvas.assets.stage_output(pid, handle, name, output, expected_kind='video')
    document = original.model_copy(update=dict(id=uuid5(command.commandId, 'editor'), revision=1, inputConnections=()))
    return publish_staged_video(canvas, command, request.itemId, name, handle, upload,
        session=session, source=source, document=document, editor_id=original.id, plan=plan,
        accepted_at=snapshot.eventCursor, provenance=provenance)
