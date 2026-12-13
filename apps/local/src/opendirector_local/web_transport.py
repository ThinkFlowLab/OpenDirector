"""Authenticated web research routes over the common service."""
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads


def add_web_routes(app,runtime,controller):
    async def body(request):
        if request.headers.get('content-type','').split(';',1)[0].strip().lower()!='application/json':
            raise ContractError('INVALID_ARGUMENT','Use application/json')
        chunks=bytearray()
        async for part in request.stream():
            chunks.extend(part)
            if len(chunks)>16384:raise ContractError('INVALID_ARGUMENT','联网请求超过大小限制。')
        return loads(bytes(chunks))

    @app.get('/api/v1/web/status')
    async def status():
        result=await run_in_threadpool(controller.work,runtime.web.status)
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/web/request')
    async def execute(request:Request):
        result=await run_in_threadpool(controller.work,runtime.web.execute,await body(request))
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/web/lookup')
    async def lookup(request:Request):
        result=await run_in_threadpool(controller.work,runtime.web.lookup,await body(request))
        return JSONResponse(result,headers={'Cache-Control':'no-store'})
