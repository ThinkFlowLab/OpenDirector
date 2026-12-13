"""Authenticated global catalog routes; requests share the public skill service."""
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse,Response
from base64 import b64decode
from urllib.parse import quote
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads


def add_skill_routes(app, runtime, controller):
    async def body(request):
        if request.headers.get('content-type','').split(';',1)[0].strip().lower()!='application/json':
            raise ContractError('INVALID_ARGUMENT','Use application/json')
        chunks=bytearray()
        async for part in request.stream():
            chunks.extend(part)
            if len(chunks)>4*1024*1024:raise ContractError('SKILL_TOO_LARGE','技能请求超过 4 MiB。')
        return loads(bytes(chunks))

    @app.post('/api/v1/skills/list')
    async def listing(request: Request):
        value=await body(request)
        result=await run_in_threadpool(controller.work,runtime.skills.listing,value)
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/skills/get')
    async def detail(request: Request):
        result=await run_in_threadpool(controller.work,runtime.skills.get,await body(request))
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/skills/action')
    async def action(request: Request):
        result=await run_in_threadpool(controller.work,runtime.skills.action,await body(request))
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/skills/preview')
    async def preview(request: Request):
        result=await run_in_threadpool(controller.work,runtime.skills.preview_import,await body(request))
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.post('/api/v1/skills/export')
    async def export(request: Request):
        result=await run_in_threadpool(controller.work,runtime.skills.export,await body(request))
        return JSONResponse(result,headers={'Cache-Control':'no-store'})

    @app.api_route('/api/v1/skills/{skill_id}/versions/{version}/download',methods=['GET','HEAD'])
    async def download(skill_id:str,version:int,request:Request):
        # Reuse the immutable public export and the normal authenticated browser
        # request, so native containers can save the same ZIP as desktop browsers.
        result=await run_in_threadpool(controller.work,runtime.skills.export,
            dict(contractVersion=1,skillId=skill_id,version=version))
        content=b64decode(result['contentBase64'],validate=True)
        return Response(content if request.method=='GET' else b'',media_type='application/zip',headers={
            'Content-Disposition':"attachment; filename=\"skill.zip\"; filename*=UTF-8''"+quote(result['filename'],safe=''),
            'Content-Length':str(len(content)),'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
