"""Authenticated global motion catalog over the same desktop and Harmony service."""
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads


def add_motion_library_routes(app, runtime, controller):
    async def body(request):
        if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
            raise ContractError('INVALID_ARGUMENT', 'Use application/json')
        chunks = bytearray()
        async for part in request.stream():
            chunks.extend(part)
            if len(chunks) > 1024 * 1024:
                raise ContractError('MOTION_LIBRARY_TOO_LARGE', '动效库请求超过1 MiB。')
        return loads(bytes(chunks))

    @app.post('/api/v1/motion-library/list')
    async def listing(request: Request):
        value = await run_in_threadpool(controller.work, runtime.motion_library.listing, await body(request))
        return JSONResponse(value, headers={'Cache-Control': 'no-store'})

    @app.post('/api/v1/motion-library/get')
    async def detail(request: Request):
        value = await run_in_threadpool(controller.work, runtime.motion_library.get, await body(request))
        return JSONResponse(value, headers={'Cache-Control': 'no-store'})

    @app.post('/api/v1/motion-library/save')
    async def save(request: Request):
        value = await run_in_threadpool(controller.work, runtime.motion_library.save, await body(request))
        return JSONResponse(value, headers={'Cache-Control': 'no-store'})

    @app.post('/api/v1/motion-library/preview')
    async def preview(request: Request):
        value = await run_in_threadpool(controller.work, runtime.motion_library.preview_save, await body(request))
        return JSONResponse(value, headers={'Cache-Control': 'no-store'})

    @app.post('/api/v1/motion-library/delete')
    async def delete(request: Request):
        value = await run_in_threadpool(controller.work, runtime.motion_library.delete, await body(request))
        return JSONResponse(value, headers={'Cache-Control': 'no-store'})

    @app.get('/api/v1/motion-library/{library_id}/versions/{version}/resources/{resource_id}')
    async def resource(library_id: str, version: int, resource_id: str):
        def read():
            value = runtime.motion_library.fixed(dict(libraryId=library_id, version=version))
            if resource_id not in value['resources']:
                raise ContractError('MOTION_LIBRARY_RESOURCE_MISSING', '动效依赖不存在。')
            return value['blobs'][resource_id], value['resources'][resource_id]['metadata']['mimeType']
        raw, mime = await run_in_threadpool(controller.work, read)
        return Response(raw, media_type=mime, headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
