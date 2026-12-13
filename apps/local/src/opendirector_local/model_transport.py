"""Authenticated model settings and dialogue over the local host."""
import asyncio
import json
from uuid import UUID

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads


def add_model_routes(app,runtime,controller):
    async def body(request):
        if request.headers.get('content-type','').split(';')[0]!='application/json':raise ContractError('INVALID_ARGUMENT','Use application/json')
        data=bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data)>512*1024:raise ContractError('INVALID_ARGUMENT','模型请求超过大小限制。')
        return loads(bytes(data))

    @app.get('/api/v1/models')
    async def catalog():return await run_in_threadpool(controller.work,runtime.models.listing)

    @app.get('/api/v1/models/revision')
    async def revision():return await run_in_threadpool(controller.work,runtime.models.revision)

    @app.post('/api/v1/models/actions')
    async def action(request:Request):
        value=await body(request)
        # Settings actions include synchronous SQLite/secure-store access around
        # provider awaits. Keep those reads off the HTTP/liveness loop and keep
        # the actual work admitted until it finishes, even after disconnection.
        def execute():return asyncio.run(runtime.models.action(value))
        return await run_in_threadpool(controller.work,execute)

    @app.get('/api/v1/chat/state')
    async def state(projectId:str,sessionId:str|None=None,requestId:str|None=None):
        try:
            UUID(projectId)
            if sessionId:UUID(sessionId)
            if requestId:UUID(requestId)
        except ValueError:raise ContractError('INVALID_ARGUMENT','Invalid projectId') from None
        return await run_in_threadpool(controller.work,runtime.chat.read,projectId,sessionId,requestId)

    @app.post('/api/v1/chat')
    async def chat(request:Request):
        reserved=await run_in_threadpool(controller.work,runtime.chat.reserve,await body(request))
        async def stream():
            async for event in runtime.chat.events(reserved):
                yield 'data: '+json.dumps(event,ensure_ascii=False)+'\n\n'
        return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})

    @app.post('/api/v1/chat/cancel')
    async def cancel(request:Request):return runtime.chat.cancel(await body(request))
