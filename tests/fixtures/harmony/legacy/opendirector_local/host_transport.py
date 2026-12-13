"""Harmony host transport: authenticated projects, durable input admission and text Agent APIs."""
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse,HTMLResponse,FileResponse,StreamingResponse,Response
from copy import deepcopy
from uuid import uuid4
import asyncio
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from opendirector_backend.kernel.commands import ReceiptUnknown
from .lifecycle import HOST
from .security import LocalSecurity,error_response
from .workspace import WorkspaceSelection
from .asset_transport import add_asset_file_routes
from .sync_transport import add_sync_routes


PROJECT_QUERIES={'project.snapshot','project.changes','operation.get','node.get','node.results','node.import_file_preview','generation.get','generation.catalog','job.list','job.get','job.wait','media.edit_context','node.result_detail','node.capabilities'}


def create_host_app(runtime, web_directory=None, *, controller, restore=True):
    @asynccontextmanager
    async def lifespan(app):
        try:
            controller.startup_progress('agent-recovery')
            await run_in_threadpool(runtime.assistant.interrupt_active)
            if not restore:await run_in_threadpool(runtime.jobs.start)
            if restore:await run_in_threadpool(controller.restore)
            # HTTP readiness is independently verified after lifespan startup;
            # a temporary project-open recovery must not permanently suppress it.
            if controller.state=='ready':controller.ready_callback()
            controller.startup_progress('http-start',phase='http')
            yield
        finally:
            try:await run_in_threadpool(controller.finish)
            finally:await run_in_threadpool(runtime.assistant.interrupt_active)

    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    app.state.host=controller
    workspace=WorkspaceSelection(runtime,controller)
    app.add_middleware(LocalSecurity,controller=controller)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])

    @app.exception_handler(ContractError)
    async def rejected(request,error):
        status=400
        if error.code in {'BOOTSTRAP_EXPIRED','UNAUTHORIZED'}:status=401
        elif error.code in {'PROJECT_NOT_FOUND','PROJECT_UNAVAILABLE','ASSET_NOT_FOUND','ASSET_FILE_MISSING','NOT_FOUND','REQUEST_NOT_FOUND'}:status=404
        elif error.code in {'PROJECT_BUSY','VERSION_CONFLICT','OPERATION_ID_REUSED','ASSET_FILE_CORRUPT','IMPORT_TOKEN_IN_USE',
                            'AGENT_PROJECT_BUSY','AGENT_VALIDATION_PENDING','AGENT_VALIDATION_BUSY','AGENT_REQUEST_ID_REUSED',
                            'AGENT_INPUT_BUSY','AGENT_INPUT_CANCELLED','AGENT_SESSION_UNSETTLED','AGENT_RECONCILIATION_REQUIRED',
                            'MODEL_CONFIGURATION_CHANGED','AGENT_STATE_CONFLICT'}:status=409
        elif error.code in {'AGENT_SESSION_NOT_FOUND','AGENT_RUN_NOT_FOUND','AGENT_RECORD_NOT_FOUND','AGENT_INPUT_NOT_FOUND','MODEL_CONFIG_NOT_FOUND','SKILL_REQUEST_NOT_FOUND'}:status=404
        elif error.code=='CAPABILITY_UNAVAILABLE':status=501
        elif error.code in {'UPLOAD_TOO_LARGE','TEXT_TOO_LARGE'}:status=413
        elif error.code.startswith('HOST_'):status=503
        elif error.code=='REQUEST_JOURNAL_UNAVAILABLE':status=503
        elif error.code in {'REQUEST_BUSY','REQUEST_CANCELLED','REQUEST_ALREADY_SENT','REQUEST_UNCONFIRMED'}:status=409
        if isinstance(error,ReceiptUnknown):
            return JSONResponse({'contractVersion':1,'code':error.code,'message':error.message,
                'capability':None,'path':error.path,'recovery':'query_operation',
                'projectId':error.project_id,'operationId':error.operation_id},status_code=503)
        return error_response(error,status)

    async def body(request,name=None):
        if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':
            raise ContractError('INVALID_ARGUMENT','Use application/json')
        raw=bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw)>1024*1024:raise ContractError('INVALID_ARGUMENT','请求超过 1 MiB。')
        value=loads(bytes(raw))
        return runtime.nodes.catalog.validate(HOST+name,value) if name else value

    @app.get('/api/v1/health')
    async def health():return dict(runtime.health(),status=controller.state)

    @app.get('/api/v1/host/status')
    async def status():return await run_in_threadpool(controller.status)

    @app.get('/api/v1/host/liveness')
    async def liveness(challenge:str):return controller.liveness(challenge)

    @app.post('/api/v1/host/stop')
    async def stop(request:Request):
        await body(request,'EmptyRequest');controller.begin_stop()
        return JSONResponse({'contractVersion':1,'state':'stopping'},status_code=202,
                            background=BackgroundTask(controller.request_stop))

    @app.get('/api/v1/capabilities')
    async def capabilities():
        refs={'system.health':('query','urn:opendirector:contracts:v1:runtime#/$defs/HealthResponse'),
              'project.list':('query','urn:opendirector:contracts:v1:project-operations#/$defs/ProjectList'),
              'project.snapshot':('query','urn:opendirector:contracts:v1:sync#/$defs/SnapshotQuery'),
              'project.changes':('query','urn:opendirector:contracts:v1:sync#/$defs/ChangesQuery'),
              'operation.get':('query','urn:opendirector:contracts:v1:commands#/$defs/OperationQuery')}
        for key,name in [('node.get','Get'),('node.results','Results'),('node.import_file_preview','ImportFilePreview')]:
            refs[key]=('query','urn:opendirector:contracts:v1:canvas#/$defs/'+name+'Query')
        refs.update({key:('command',profile.schema_ref) for key,profile in runtime.commands.definitions.items()})
        if runtime.media_edits:
            for key,name in [('media.edit_context','MediaEditContext'),('node.result_detail','ResultDetail'),('node.capabilities','Capabilities')]:
                refs[key]=('query','urn:opendirector:contracts:v1:canvas#/$defs/'+name+'Query')
        refs['agent.query']=('query','urn:opendirector:contracts:v1:assistant#/$defs/Query')
        for key,name in [('agent.session.create','SessionCreateRequest'),('agent.run.submit','SubmitRequest'),
                         ('agent.session.draft','DraftSaveRequest'),('agent.run.stop','StopRequest'),('agent.run.reconcile','ReconcileRequest'),('agent.run.resume','ResumeRequest')]:
            refs[key]=('command','urn:opendirector:contracts:v1:assistant#/$defs/'+name)
        for key,name in [('skills.list','ListRequest'),('skills.get','GetRequest'),('skills.action','Action'),('skills.preview','ImportPreviewRequest'),('skills.export','ExportRequest')]:
            refs[key]=('query' if key in {'skills.list','skills.get','skills.preview','skills.export'} else 'command','urn:opendirector:contracts:v1:skills#/$defs/'+name)
        for key,name in [('job.list','List'),('job.get','Get'),('job.wait','Wait')]:
            refs[key]=('query','urn:opendirector:contracts:v1:jobs#/$defs/'+name+'Query')
        for key,name in [('generation.get','GenerationGet'),('generation.catalog','GenerationCatalog')]:
            refs[key]=('query','urn:opendirector:contracts:v1:canvas#/$defs/'+name+'Query')
        refs['models.catalog']=('query','urn:opendirector:contracts:v1:models#/$defs/Catalog')
        refs['models.action']=('command','urn:opendirector:contracts:v1:models#/$defs/Action')
        return runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:runtime#/$defs/CapabilityCatalog',{
            'contractVersion':1,'projectFormats':[2],'nodeTypes':[{'definition':d,'availability':{'available':True,'reason':None,'plannedMilestone':None}} for d in runtime.nodes.definitions() if d['kind'] in ({'text','image','audio','video','timeline'} if runtime.media_validation else {'text','image'})],'documentEditors':[],
            'capabilities':[{'key':key,'kind':kind,'schemaRef':ref,'availability':{
                'available':True,'reason':None,'plannedMilestone':None}} for key,(kind,ref) in refs.items()]})

    from .media_transfers import install_media_transfers
    add_asset_file_routes(app,runtime,allowed_kinds={'text','image','audio','video'} if runtime.media_validation else {'text','image'},check_publication=runtime.publication_check.ensure)
    install_media_transfers(app)
    add_sync_routes(app,runtime)
    from .skill_transport import add_skill_routes
    add_skill_routes(app,runtime,controller)

    @app.get('/api/v1/skills/requests/{identity}')
    async def skill_request(identity:str):
        return await run_in_threadpool(controller.work,runtime.skills.request,identity)

    @app.get('/api/v1/skills/requests')
    async def skill_requests():
        return await run_in_threadpool(controller.work,runtime.skills.requests)

    @app.get('/api/v1/validation/skill-3d')
    async def skill_fixture():
        if runtime.context_validation is None:raise ContractError('CAPABILITY_UNAVAILABLE','Fixed skill fixture is not enabled')
        from .harmony_context import skill_fixture
        return skill_fixture()

    @app.post('/api/v1/validation/context-3d')
    async def context_session(request:Request):
        if runtime.context_validation is None:raise ContractError('CAPABILITY_UNAVAILABLE','Context validation is not enabled')
        return await run_in_threadpool(controller.work,runtime.context_validation.create,await body(request))

    @app.get('/api/v1/validation/context-3d')
    async def context_profile(projectId:str,sessionId:str):
        if runtime.context_validation is None:return dict(contractVersion=1,projectId=projectId,sessionId=sessionId,profile=None)
        return await run_in_threadpool(controller.work,runtime.context_validation.describe,projectId,sessionId)

    @app.get('/api/v1/agent/tools')
    async def agent_tools():return runtime.agent_tools.registry.describe()

    @app.post('/api/v1/agent/query')
    async def agent_query(request:Request):
        return await run_in_threadpool(controller.work,runtime.assistant.query,await body(request))

    @app.get('/api/v1/models')
    async def model_catalog():return await run_in_threadpool(controller.work,runtime.models.listing)

    @app.get('/api/v1/models/revision')
    async def model_revision():return await run_in_threadpool(controller.work,runtime.models.revision)

    @app.post('/api/v1/models/actions')
    async def model_action(request:Request):
        value=await body(request)
        def execute():return asyncio.run(runtime.text_agent.model_action(value))
        return await run_in_threadpool(controller.work,execute)

    @app.post('/api/v1/agent/session')
    async def agent_session(request:Request):
        return await run_in_threadpool(controller.work,runtime.text_agent.session,await body(request))

    @app.post('/api/v1/agent/draft')
    async def agent_draft(request:Request):
        return await run_in_threadpool(controller.work,runtime.text_agent.draft,await body(request))

    @app.post('/api/v1/agent/inputs/prepare')
    async def agent_prepare(request:Request):
        return await run_in_threadpool(controller.work,runtime.text_agent.prepare,await body(request))

    @app.get('/api/v1/agent/inputs')
    async def agent_inputs(projectId:str,sessionId:str,before:int=0):
        return await run_in_threadpool(controller.work,runtime.text_agent.listing,projectId,sessionId,before)

    @app.get('/api/v1/agent/inputs/{identity}')
    async def agent_input(identity:str,projectId:str):
        return await run_in_threadpool(controller.work,runtime.text_agent.lookup,projectId,identity)

    @app.post('/api/v1/projects/{project_id}/agent-inputs/{identity}/discard')
    async def discard_agent_input(project_id:str,identity:str,request:Request):
        await body(request,'EmptyRequest')
        return await run_in_threadpool(controller.work,runtime.text_agent.discard,project_id,identity)

    @app.post('/api/v1/agent/submit')
    async def agent_submit(request:Request):
        origin='ui' if request.state.session_mode=='cookie' else 'http'
        result=await run_in_threadpool(controller.work,runtime.text_agent.submit,await body(request),origin=origin)
        return JSONResponse(result,status_code=202,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/agent/stop')
    async def agent_stop(request:Request):
        return await run_in_threadpool(controller.work,runtime.agent_engine.stop,await body(request))

    @app.post('/api/v1/agent/resume')
    async def resume_agent(request:Request):
        result=await run_in_threadpool(controller.work,runtime.agent_recovery.resume,await body(request))
        return JSONResponse(result,status_code=202,headers={'Cache-Control':'no-store'})

    @app.get('/api/v1/agent/resume-requests')
    async def resume_requests(projectId:str,runId:str):
        return await run_in_threadpool(controller.work,runtime.agent_recovery.listing,projectId,runId)

    @app.post('/api/v1/agent/reconcile')
    async def agent_reconcile(request:Request):
        return await run_in_threadpool(controller.work,runtime.agent_engine.reconcile,await body(request))

    @app.get('/api/v1/agent/artifacts')
    async def agent_artifacts(projectId:str,runId:str,after:int=0):
        return await run_in_threadpool(controller.work,runtime.text_agent.artifacts,projectId,runId,after)

    @app.get('/api/v1/agent/artifacts/{operation_id}')
    async def agent_artifact(operation_id:str,projectId:str,runId:str,offset:int=0):
        return await run_in_threadpool(controller.work,runtime.text_agent.artifact,projectId,runId,operation_id,offset)

    def validation():
        if runtime.agent_validation is None:
            raise ContractError('CAPABILITY_UNAVAILABLE','Fixed Agent validation is not enabled')
        return runtime.agent_validation

    @app.get('/api/v1/validation/agent-3b')
    async def read_agent_validation(projectId:str):
        return await run_in_threadpool(controller.work,validation().read,projectId)

    @app.post('/api/v1/validation/agent-3b')
    async def run_agent_validation(request:Request):
        return await run_in_threadpool(controller.work,validation().run,await body(request))

    @app.post('/api/v1/validation/agent-3b/reconcile')
    async def reconcile_agent_validation(request:Request):
        return await run_in_threadpool(controller.work,validation().reconcile,await body(request))

    @app.post('/api/v1/projects/{project_id}/publication-check')
    async def publication_check(project_id:str,request:Request):
        await body(request,'EmptyRequest')
        return await run_in_threadpool(controller.work,runtime.publication_check.run,project_id)

    @app.get('/api/v1/validation/sample.png')
    async def sample_image():
        page=Path(web_directory)/'sample.png' if web_directory else None
        if page is None or not page.is_file():raise ContractError('CAPABILITY_UNAVAILABLE','PNG sample is not bundled')
        return FileResponse(page,media_type='image/png',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

    @app.post('/api/v1/commands')
    async def submit(request:Request):
        value=await body(request)
        origin='ui' if request.state.session_mode=='cookie' else 'http'
        return await run_in_threadpool(controller.work,runtime.commands.submit,value,origin=origin)

    @app.get('/api/v1/requests')
    async def retained_requests():
        return await run_in_threadpool(controller.work,runtime.requests.listing)

    @app.post('/api/v1/requests/prepare')
    async def prepare_request(request:Request):
        return await run_in_threadpool(controller.work,runtime.requests.prepare,await body(request))

    def interrupted_response():
        async def disconnected():
            yield b'{'
            raise OSError('Controlled stage-2E response disconnection')
        return StreamingResponse(disconnected(),media_type='application/json')

    @app.get('/api/v1/requests/{identity}')
    async def get_request(identity:str):
        return await run_in_threadpool(controller.work,runtime.requests.get,identity)

    @app.post('/api/v1/requests/{identity}/submit')
    async def submit_retained(identity:str,request:Request):
        value=await body(request)
        if not isinstance(value,dict) or set(value)!={'contractVersion','validationFault'} or value['contractVersion']!=1:
            raise ContractError('INVALID_ARGUMENT','Use a fixed validation mode and contractVersion')
        mode=value['validationFault']
        origin='ui' if request.state.session_mode=='cookie' else 'http'
        result=await run_in_threadpool(controller.work,runtime.requests.submit,identity,origin=origin,validation_fault=mode)
        if mode in {'disconnect_before_submit','disconnect_after_commit'}:return interrupted_response()
        if mode=='malformed_after_commit':return Response('{invalid',media_type='application/json')
        if mode=='wrong_identity_after_commit':
            result=deepcopy(result)
            if result['receipt']:result['receipt']['operationId']=str(uuid4())
        return result

    @app.post('/api/v1/requests/{identity}/reconcile')
    async def reconcile_request(identity:str,request:Request):
        await body(request,'EmptyRequest')
        return await run_in_threadpool(controller.work,runtime.requests.reconcile,identity)

    @app.post('/api/v1/requests/{identity}/cancel')
    async def cancel_request(identity:str,request:Request):
        await body(request,'EmptyRequest')
        return await run_in_threadpool(controller.work,runtime.requests.cancel,identity)

    @app.post('/api/v1/requests/{identity}/acknowledge')
    async def acknowledge_request(identity:str,request:Request):
        value=await body(request)
        if not isinstance(value,dict) or set(value)!={'contractVersion','requestFingerprint'} or value['contractVersion']!=1:
            raise ContractError('INVALID_ARGUMENT','Acknowledge the exact retained request fingerprint')
        return await run_in_threadpool(controller.work,runtime.requests.acknowledge,identity,value['requestFingerprint'])

    @app.post('/api/v1/query')
    async def query(request:Request):
        value=await body(request)
        if not isinstance(value,dict) or value.get('query') not in PROJECT_QUERIES:
            raise ContractError('CAPABILITY_UNAVAILABLE','Query not installed in this project-storage build')
        if value['query']=='job.wait':
            from time import monotonic
            runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:jobs#/$defs/WaitQuery',value)
            deadline=monotonic()+value['payload']['timeoutMs']/1000
            sample={**value,'payload':{**value['payload'],'timeoutMs':0}}
            while True:
                response=await run_in_threadpool(controller.work,runtime.queries.execute,sample)
                remaining=deadline-monotonic()
                if not response['timedOut'] or remaining<=0:return response
                await asyncio.sleep(min(.1,remaining))
        return await run_in_threadpool(controller.work,runtime.queries.execute,value)

    @app.get('/api/v1/projects')
    async def projects():return await run_in_threadpool(controller.work,runtime.projects.list_projects)

    @app.get('/api/v1/workspace')
    async def describe():return await run_in_threadpool(controller.work,workspace.describe)

    @app.post('/api/v1/workspace/enter')
    async def enter(request:Request):
        value=await body(request)
        # A verification page never creates an implicit/default project on entry.
        runtime.nodes.catalog.validate(HOST+'WorkspaceEnterInput',value)
        if value['projectId'] is None:
            raise ContractError('INVALID_ARGUMENT','Choose an explicit project for this validation page')
        return await run_in_threadpool(controller.work,workspace.enter,value)

    @app.post('/api/v1/projects/{project_id}/open')
    async def open_project(project_id:str,request:Request):
        await body(request,'EmptyRequest')
        return await run_in_threadpool(controller.work,controller.open_project,project_id)

    @app.post('/api/v1/projects/{project_id}/close')
    async def close_project(project_id:str,request:Request):
        await body(request,'EmptyRequest')
        return await run_in_threadpool(controller.close_project,project_id)

    @app.get('/api/v1/session')
    async def session(request:Request):
        return {'contractVersion':1,'instanceId':controller.instance_id,'csrfToken':request.state.csrf_token}

    @app.post('/api/v1/host/bootstrap')
    async def bootstrap(request:Request):
        await body(request,'EmptyRequest')
        return {'contractVersion':1,'url':controller.url+'/bootstrap#code='+controller.auth.bootstrap()}

    @app.post('/api/v1/session/exchange')
    async def exchange(request:Request):
        value=await body(request,'ExchangeRequest')
        token,csrf=controller.auth.exchange(value['code'])
        response=JSONResponse({'contractVersion':1,'instanceId':controller.instance_id,'csrfToken':csrf})
        response.set_cookie(controller.auth.cookie_name,token,httponly=True,samesite='strict',max_age=43200,path='/')
        response.headers['Cache-Control']='no-store'
        return response

    @app.get('/bootstrap')
    async def bootstrap_page():
        return HTMLResponse('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>OpenDirector</title>
<p id="message">正在连接项目存储检查…</p><script>
const code=new URLSearchParams(location.hash.slice(1)).get('code');history.replaceState(null,'','/bootstrap');
(async()=>{try{if(!code)throw Error();const r=await fetch('/api/v1/session/exchange',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,code})});if(!r.ok)throw Error();location.replace('/project-check')}catch{document.getElementById('message').textContent='连接入口已失效，请返回宿主管理后重新打开项目存储检查。'}})();
</script></html>''',headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
 'Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"})

    @app.get('/project-check')
    async def project_page():
        page=Path(web_directory)/'index.html' if web_directory else None
        if page is None or not page.is_file():raise ContractError('CAPABILITY_UNAVAILABLE','Project check page not bundled')
        return FileResponse(page,media_type='text/html',headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'"})

    @app.get('/project-check/{script}')
    async def project_script(script:str):
        if script not in {'project-sync.js','requests.js','agent-check.js','text-agent.js','creative-input.js','task-agent.js','page.js'} or not web_directory:
            raise ContractError('NOT_FOUND','Project check script not found')
        return FileResponse(Path(web_directory)/script,media_type='text/javascript',headers={
            'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

    from .harmony_media_transport import add_media_validation_routes
    add_media_validation_routes(app,runtime,controller,web_directory,body)

    @app.api_route('/api/{path:path}',methods=['GET','POST','DELETE','PUT','PATCH'])
    async def unavailable(path):
        return error_response(ContractError('CAPABILITY_UNAVAILABLE',
            'Only text Agent and project text/PNG capabilities are installed; media and network tools are not enabled'),501)
    return app
