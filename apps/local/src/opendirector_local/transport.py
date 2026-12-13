"""Thin local transport over the shared command dispatcher."""
from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from asyncio import sleep
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.background import BackgroundTask
from starlette.middleware.cors import CORSMiddleware

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from opendirector_backend.capabilities import RUNTIME
from opendirector_backend.kernel.commands import ReceiptUnknown,creation_project_id,request_fingerprint

from .bootstrap import Runtime, create_runtime
from .asset_transport import add_asset_routes
from .sync_transport import add_sync_routes
from .lifecycle import HostLifecycle,HOST
from .security import LocalSecurity
from .workspace import WorkspaceSelection
from .view_preferences import ProjectViewPreferences
from .model_transport import add_model_routes
from .agent_transport import add_agent_routes
from .skill_transport import add_skill_routes
from .motion_library_transport import add_motion_library_routes
from .web_transport import add_web_routes
from .project_archive_transport import add_project_archive_routes


def create_app(runtime: Runtime | None = None, web_directory: Path | None = None, *, controller=None,restore=False) -> FastAPI:
    runtime = runtime or create_runtime()
    runtime.motion_frames.configure(web_directory)
    controller=controller or HostLifecycle(runtime)
    @asynccontextmanager
    async def lifespan(_app):
        try:
            await run_in_threadpool(runtime.assistant.interrupt_active)
            controller.startup_progress('assistant-prepare',phase='initializing')
            try:
                await run_in_threadpool(runtime.agent_engine.prepare)
            except ContractError as error:
                # Agent dependencies are optional on desktop. A failed/bounded
                # preparation affects the assistant, not access to user data.
                controller.startup_progress('assistant-unavailable',phase='initializing',code=error.code)
            if restore:
                await run_in_threadpool(controller.restore)
                if controller.state=='ready':controller.ready_callback()
            elif controller.state not in {'stopping','stopped'}:
                await run_in_threadpool(runtime.recycle.emptying.resume)
                await run_in_threadpool(runtime.jobs.start)
            if controller.state=='ready':
                controller.startup_progress('http-start',phase='http')
                runtime.agent_engine.start_reconciliation(runtime.projects.open_ids(),work=controller.work)
                controller.loading.start()
            yield
        finally:
            try:
                await run_in_threadpool(controller.loading.close)
                await run_in_threadpool(runtime.agent_engine.close)
                if restore:await run_in_threadpool(controller.finish)
                else:await run_in_threadpool(runtime.jobs.stop)
            finally:
                await run_in_threadpool(runtime.recycle.emptying.close)
                await run_in_threadpool(runtime.archives.close)
                await run_in_threadpool(runtime.project_archives.close)
    app = FastAPI(title="OpenDirector local", docs_url=None, redoc_url=None, openapi_url=None,lifespan=lifespan)
    app.state.host=controller
    add_project_archive_routes(app,runtime,controller)
    canvas_workspace=WorkspaceSelection(runtime,controller)
    view_preferences=ProjectViewPreferences(runtime)
    app.add_middleware(LocalSecurity,controller=controller)
    if controller.dev_origins:
        app.add_middleware(CORSMiddleware,allow_origins=sorted(controller.dev_origins),allow_credentials=True,
            allow_methods=['GET','HEAD','POST','DELETE'],allow_headers=['Content-Type','X-OpenDirector-CSRF'])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get('/api/v1/motion/font')
    async def motion_font(fingerprint:str):
        from fastapi.responses import Response
        raw=await run_in_threadpool(controller.work,runtime.motion_frames.font.read,fingerprint)
        return Response(raw,media_type='font/otf',headers={'Cache-Control':'private, max-age=31536000, immutable'})

    @app.exception_handler(ContractError)
    async def contract_error(_request: Request, error: ContractError) -> JSONResponse:
        value = {"contractVersion": 1, "code": error.code, "message": error.message,
                 "capability": error.message if error.code == "CAPABILITY_UNAVAILABLE" else None,
                 "path": error.path}
        status = 400
        if isinstance(error, ReceiptUnknown):
            value.update(recovery='query_operation', projectId=error.project_id, operationId=error.operation_id)
            status = 503
        elif error.code == 'OPERATION_ID_REUSED':
            status = 409
        elif error.code in {'SKILL_OPERATION_ID_REUSED','SKILL_VERSION_CONFLICT','SKILL_CURSOR_STALE','SKILL_READ_ONLY','SKILL_ID_CONFLICT'}:
            status = 409
        elif error.code in {'SKILL_NOT_FOUND','SKILL_VERSION_NOT_FOUND'}:
            status = 404
        elif error.code in {'AGENT_REQUEST_ID_REUSED','AGENT_PROJECT_BUSY','AGENT_STATE_CONFLICT',
                            'AGENT_RECONCILIATION_REQUIRED','AGENT_UNSETTLED_WORK','AGENT_CONTROL_ID_REUSED',
                            'AGENT_RUN_OWNED','AGENT_RESUME_UNAVAILABLE','AGENT_SESSION_UNSETTLED'}:
            status = 409
        elif error.code in {'AGENT_SESSION_NOT_FOUND','AGENT_RUN_NOT_FOUND','AGENT_RECORD_NOT_FOUND'}:
            status = 404
        elif error.code == 'CAPABILITY_UNAVAILABLE':
            status = 501
        elif error.code in {'ASSET_NOT_FOUND','ASSET_FILE_MISSING','PROJECT_NOT_FOUND','NOT_FOUND'}:
            status = 404
        elif error.code=='ASSET_DELETED':status=410
        elif error.code=='MOTION_DOWNLOAD_EXPIRED':status=410
        elif error.code=='PROJECT_PURGED':status=410
        elif error.code=='PROJECT_PURGING':status=409
        elif error.code=='RECYCLE_BATCH_NOT_FOUND':status=404
        elif error.code in {'ASSET_FILE_CORRUPT','IMPORT_TOKEN_IN_USE'}:
            status = 409
        elif error.code in {'SNAPSHOT_CHANGED','VERSION_CONFLICT'}:status=409
        elif error.code in {'UPLOAD_TOO_LARGE','TEXT_TOO_LARGE'}:
            status = 413
        elif error.code in {'MEDIA_TOOL_UNAVAILABLE','MEDIA_PROBE_TIMEOUT','WAVEFORM_TIMEOUT','WAVEFORM_UNAVAILABLE'}:
            status = 503
        elif error.code.startswith('HOST_'):
            status=503
        elif error.code in {'PROJECT_BUSY','PROJECT_TRASHED'}:status=409
        elif error.code in {'UNAUTHORIZED','BOOTSTRAP_EXPIRED'}:status=401
        runtime.nodes.catalog.validate(RUNTIME + "ErrorResponse", value)
        return JSONResponse(value, status_code=status)

    async def json_request(request):
        if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
            raise ContractError('INVALID_ARGUMENT', 'Use application/json')
        return loads(await request.body())

    @app.get('/api/v1/timeline/font')
    async def timeline_font(fingerprint:str):
        from opendirector_backend.modules.timeline.fonts import font_file,font_identity
        from starlette.responses import Response
        if fingerprint!=font_identity():raise ContractError('SUBTITLE_FONT_CHANGED','字幕字体已变化。')
        data=await run_in_threadpool(font_file().read_bytes)
        return Response(data,media_type='font/otf',headers={'Cache-Control':'private, max-age=31536000, immutable','X-Content-Type-Options':'nosniff'})

    @app.get("/api/v1/health")
    async def health() -> dict:
        return dict(runtime.health(),status=controller.state)

    @app.get("/api/v1/capabilities")
    async def capabilities() -> dict:
        return runtime.capabilities.describe()

    @app.post("/api/v1/commands")
    async def submit(request: Request) -> dict:
        value = await json_request(request)
        def execute():
            runtime.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/ReplayableCommand',value)
            project_id=creation_project_id(value['operationId']) if value['command']=='project.create' else value['projectId']
            inserted=runtime.recycle.ledger.observe(project_id,value['operationId'],request_fingerprint(value))
            # Attribution is descriptive; authentication and permissions remain
            # owned by LocalSecurity and the public command dispatcher.
            origin='ui' if request.state.session_mode=='cookie' else 'cli' if request.headers.get('x-opendirector-client')=='cli' else 'http'
            try:receipt=runtime.commands.submit(value,origin=origin)
            except ContractError as error:
                if inserted and not isinstance(error,ReceiptUnknown):runtime.recycle.ledger.acknowledge(project_id,value['operationId'])
                raise
            if value['command']=='project.trash' and receipt['outcome']=='applied':
                try:canvas_workspace.after_trash(project_id)
                except (ContractError,OSError):
                    import logging
                    logging.getLogger(__name__).warning('Canvas was moved; workspace selection will be reconciled on the next visit')
            return receipt
        work=controller.exclusive_work if isinstance(value,dict) and value.get('command') in runtime.recycle.commands else controller.work
        return await run_in_threadpool(work,execute)

    @app.post('/api/v1/operations/acknowledge')
    async def acknowledge(request: Request):
        value=runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:recycle#/$defs/Acknowledge',await json_request(request))
        def acknowledge_receipt():
            result=runtime.commands.operation({'contractVersion':1,'projectId':value['projectId'],'query':'operation.get',
                'payload':{'operationId':value['operationId']}})
            with controller._condition:
                if result['status']!='found' and (controller._work>1 or controller._requests>1):
                    return {'contractVersion':1,'acknowledged':False}
            runtime.recycle.ledger.acknowledge(value['projectId'],value['operationId'])
            return {'contractVersion':1,'acknowledged':True}
        return await run_in_threadpool(controller.work,acknowledge_receipt)

    @app.get('/api/v1/projects/trash')
    async def recycle_list():return await run_in_threadpool(controller.work,runtime.recycle.list)

    @app.post('/api/v1/projects/trash/empty')
    async def empty_recycle(request:Request):
        value=await json_request(request)
        return await run_in_threadpool(controller.exclusive_work,runtime.recycle.emptying.start,value)

    @app.get('/api/v1/projects/trash/empty/{operation_id}')
    async def empty_recycle_status(operation_id:str):
        return await run_in_threadpool(controller.work,runtime.recycle.emptying.get,operation_id)

    @app.post('/api/v1/projects/trash/empty/{operation_id}/retry')
    async def retry_empty_recycle(operation_id:str,request:Request):
        value=runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:recycle#/$defs/EmptyRetryRequest',await json_request(request))
        if value['operationId']!=operation_id:raise ContractError('INVALID_ARGUMENT','清理请求身份不匹配。')
        return await run_in_threadpool(controller.work,runtime.recycle.emptying.retry,value)

    @app.get('/api/v1/projects/{project_id}/delete-check')
    async def delete_check(project_id:str):return await run_in_threadpool(controller.work,runtime.recycle.check,project_id)

    @app.get('/api/v1/projects/{project_id}/view')
    async def read_view(project_id:str):return await run_in_threadpool(controller.work,view_preferences.read,project_id)

    @app.post('/api/v1/projects/{project_id}/view')
    async def save_view(project_id:str,request:Request):
        return await run_in_threadpool(controller.work,view_preferences.save,project_id,await json_request(request))

    @app.post('/api/v1/query')
    async def query(request: Request) -> dict:
        value = await json_request(request)
        if isinstance(value,dict) and value.get('query')=='job.wait':
            runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:jobs#/$defs/WaitQuery',value)
            deadline=monotonic()+value['payload']['timeoutMs']/1000
            sample={**value,'payload':{**value['payload'],'timeoutMs':0}}
            while True:
                response=await run_in_threadpool(controller.work,runtime.queries.execute,sample)
                remaining=deadline-monotonic()
                if not response['timedOut'] or remaining<=0:return response
                # Long observation does not occupy the shared command worker pool.
                await sleep(min(.1,remaining))
        return await run_in_threadpool(controller.work,runtime.queries.execute, value)

    @app.get('/api/v1/host/status')
    async def host_status():return await run_in_threadpool(controller.status)

    @app.get('/api/v1/host/liveness')
    async def host_liveness(challenge:str):return controller.liveness(challenge)

    @app.get('/api/v1/session')
    async def session(request:Request):
        return {'contractVersion':1,'instanceId':controller.instance_id,'csrfToken':request.state.csrf_token}

    @app.post('/api/v1/host/bootstrap')
    async def bootstrap(request:Request):
        runtime.nodes.catalog.validate(HOST+'EmptyRequest',await json_request(request))
        origin=controller.url or str(request.base_url).rstrip('/')
        return {'contractVersion':1,'url':origin+'/bootstrap#code='+controller.auth.bootstrap()}

    @app.post('/api/v1/session/exchange')
    async def exchange(request:Request):
        value=runtime.nodes.catalog.validate(HOST+'ExchangeRequest',await json_request(request))
        token,csrf=controller.auth.exchange(value['code'])
        response=JSONResponse({'contractVersion':1,'instanceId':controller.instance_id,'csrfToken':csrf})
        response.set_cookie(controller.auth.cookie_name,token,httponly=True,samesite='strict',max_age=12*3600,path='/')
        response.headers['Cache-Control']='no-store'
        return response

    @app.post('/api/v1/host/stop')
    async def stop(request:Request):
        runtime.nodes.catalog.validate(HOST+'EmptyRequest',await json_request(request))
        controller.begin_stop()
        return JSONResponse({'contractVersion':1,'state':'stopping'},status_code=202,background=BackgroundTask(controller.request_stop))

    @app.get('/api/v1/projects')
    async def projects():return await run_in_threadpool(controller.work,runtime.projects.list_projects)

    @app.get('/api/v1/workspace')
    async def workspace_info():
        return await run_in_threadpool(controller.work,canvas_workspace.describe)

    @app.post('/api/v1/workspace/enter')
    async def enter_workspace(request: Request):
        return await run_in_threadpool(controller.work,canvas_workspace.enter,await json_request(request))

    @app.post('/api/v1/workspace/activity')
    async def workspace_activity(request: Request):
        value=runtime.nodes.catalog.validate(HOST+'WorkspaceActivityInput',await json_request(request))
        return controller.loading.activity(value)

    @app.post('/api/v1/workspace/start/complete')
    async def complete_project_start(request: Request):
        return await run_in_threadpool(controller.work,canvas_workspace.complete_start,await json_request(request))

    @app.post('/api/v1/projects/{project_id}/open')
    async def open_project(project_id:str,request:Request):
        runtime.nodes.catalog.validate(HOST+'EmptyRequest',await json_request(request))
        return await run_in_threadpool(controller.work,controller.open_project,project_id)

    @app.post('/api/v1/projects/{project_id}/close')
    async def close_project(project_id:str,request:Request):
        runtime.nodes.catalog.validate(HOST+'EmptyRequest',await json_request(request))
        return await run_in_threadpool(controller.close_project,project_id)

    @app.get('/bootstrap',response_class=HTMLResponse)
    async def bootstrap_page():
        return HTMLResponse('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>OpenDirector</title>
<p id="message">正在连接本地工作台…</p><script>
const code=new URLSearchParams(location.hash.slice(1)).get('code');history.replaceState(null,'','/bootstrap');
(async()=>{try{if(!code)throw Error();const r=await fetch('/api/v1/session/exchange',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,code})});if(!r.ok)throw Error();location.replace('/')}catch{document.getElementById('message').textContent='连接链接已失效，请通过工作台启动入口重新打开。'}})();
</script></html>''',headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})

    add_asset_routes(app,runtime)
    from .render_transport import add_render_routes
    add_render_routes(app,runtime)
    add_model_routes(app,runtime,controller)
    add_skill_routes(app,runtime,controller)
    add_motion_library_routes(app,runtime,controller)
    add_agent_routes(app,runtime,controller)
    add_web_routes(app,runtime,controller)
    add_sync_routes(app,runtime)

    if web_directory is not None:
        directory = web_directory.resolve()
        if not (directory / "index.html").is_file():
            raise ContractError("WEB_BUILD_MISSING", str(directory))
        app.mount("/", StaticFiles(directory=directory, html=True), name="web")
    else:
        @app.get("/", response_class=HTMLResponse)
        async def landing() -> str:
            return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>OpenDirector</title>
<h1>OpenDirector 本地工作台</h1><p id="state" role="status">正在连接…</p><button id="exit" disabled>退出工作台</button>
<script>let csrf;const state=document.getElementById('state'),button=document.getElementById('exit');
fetch('/api/v1/session').then(async r=>{if(!r.ok)throw Error();csrf=(await r.json()).csrfToken;state.textContent='本机已连接';button.disabled=false}).catch(()=>{state.textContent='请通过工作台启动入口重新打开。'});
button.onclick=async()=>{button.disabled=true;try{const r=await fetch('/api/v1/host/stop',{method:'POST',headers:{'Content-Type':'application/json','X-OpenDirector-CSRF':csrf},body:JSON.stringify({contractVersion:1})});if(!r.ok)throw Error();state.textContent='已请求退出'}catch{state.textContent='退出尚未确认，请检查工作台状态。';button.disabled=false}};
</script></html>'''
    return app
