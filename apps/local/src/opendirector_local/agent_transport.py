"""Agent runtime admission and observation; no CLI or chat coupling."""
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse,Response

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads


def add_agent_routes(app, runtime, controller):
    @app.get('/api/v1/agent/readiness')
    async def agent_readiness():
        error = runtime.agent_engine.availability_error()
        if error is None:
            return Response(status_code=204,headers={'Cache-Control':'no-store'})
        value = dict(contractVersion=1,code=error.code,message=error.message,path=error.path,capability=None)
        runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:runtime#/$defs/ErrorResponse',value)
        return JSONResponse(value,status_code=503,headers={'Cache-Control':'no-store'})

    async def body(request):
        if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
            raise ContractError('INVALID_ARGUMENT', 'Use application/json')
        return loads(await request.body())

    @app.post('/api/v1/agent/query')
    async def query_agent(request: Request):
        value = await body(request)
        response = await run_in_threadpool(controller.work, runtime.assistant.query, value)
        return JSONResponse(response, headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/agent/session')
    async def create_session(request: Request):
        response = await run_in_threadpool(controller.work, runtime.agent_engine.create_session, await body(request))
        return JSONResponse(response, headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/agent/submit')
    async def submit_agent(request: Request):
        value = await body(request)
        origin = 'ui' if request.state.session_mode == 'cookie' else 'cli' if request.headers.get('x-opendirector-client') == 'cli' else 'http'
        response = await run_in_threadpool(controller.work, runtime.agent_engine.submit, value, origin=origin)
        return JSONResponse(response, status_code=202, headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/agent/draft')
    async def save_draft(request: Request):
        value=await body(request)
        runtime.assistant.store.validate('DraftSaveRequest',value)
        result=await run_in_threadpool(controller.work,runtime.assistant.save_draft,
            value['projectId'],value['sessionId'],value['draft'],value['expectedRevision'])
        return JSONResponse(dict(contractVersion=1,projectId=value['projectId'],session=result),headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/agent/stop')
    async def stop_agent(request: Request):
        response = await run_in_threadpool(controller.work, runtime.agent_engine.stop, await body(request))
        return JSONResponse(response, headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/agent/reconcile')
    async def reconcile_agent(request: Request):
        response=await run_in_threadpool(controller.work,runtime.agent_engine.reconcile,await body(request))
        return JSONResponse(response,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/agent/resume')
    async def resume_agent(request: Request):
        response=await run_in_threadpool(controller.work,runtime.agent_engine.resume,await body(request))
        return JSONResponse(response,status_code=202,headers={'Cache-Control':'no-store'})
