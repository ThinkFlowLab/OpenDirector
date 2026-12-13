"""Authenticated, streamed project archive transfers; no client filesystem paths."""
from urllib.parse import quote
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse,StreamingResponse,Response
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from opendirector_backend.modules.project_archives.codec import MAX_BYTES


def add_project_archive_routes(app,runtime,controller):
    service=runtime.project_archives
    async def body(request):
        if request.headers.get('content-type','').split(';')[0]!='application/json':raise ContractError('INVALID_ARGUMENT','Use application/json')
        data=bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data)>65536:raise ContractError('INVALID_ARGUMENT','归档请求过大。')
        return loads(bytes(data))
    @app.post('/api/v1/project-archives/export')
    async def export(request:Request):return JSONResponse(await run_in_threadpool(controller.work,service.start,'export',await body(request)),status_code=202,headers={'Cache-Control':'no-store'})
    @app.post('/api/v1/project-archives/import')
    async def import_(request:Request):return JSONResponse(await run_in_threadpool(controller.work,service.start,'import',await body(request)),status_code=202,headers={'Cache-Control':'no-store'})
    @app.get('/api/v1/project-archives/tasks')
    async def tasks():return JSONResponse(await run_in_threadpool(controller.work,service.pending),headers={'Cache-Control':'no-store'})
    @app.get('/api/v1/project-archives/tasks/{operation_id}')
    async def task(operation_id:str):return JSONResponse(await run_in_threadpool(controller.work,service.task,operation_id),headers={'Cache-Control':'no-store'})
    @app.post('/api/v1/project-archives/acknowledge')
    async def acknowledge(request:Request):
        value=service.checked('TaskRequest',await body(request));return JSONResponse(await run_in_threadpool(controller.work,service.acknowledge,value['operationId']))
    @app.post('/api/v1/project-archives/cancel')
    async def cancel(request:Request):
        value=service.checked('TaskRequest',await body(request));return JSONResponse(await run_in_threadpool(controller.work,service.cancel,value['operationId']))
    @app.post('/api/v1/project-archives/uploads/{upload_id}')
    async def upload(upload_id:str,request:Request):
        if request.headers.get('content-type','').split(';')[0]!='application/octet-stream':raise ContractError('INVALID_ARGUMENT','Use application/octet-stream')
        out=await run_in_threadpool(controller.work,service.begin_upload,upload_id);size=0
        try:
            async for part in request.stream():
                if controller.state in {'stopping','stopped'}:raise ContractError('HOST_STOPPING','宿主正在停止。')
                size+=len(part)
                if size>MAX_BYTES:raise ContractError('PROJECT_ARCHIVE_TOO_LARGE','工程包超过 8 GiB。')
                await run_in_threadpool(service.write_upload,out,part)
            await run_in_threadpool(service.files.sync,out);out.close()
            result=await run_in_threadpool(controller.work,service.finish_upload,upload_id)
            return JSONResponse(result,headers={'Cache-Control':'no-store'})
        finally:
            out.close();await run_in_threadpool(service.abort_upload,upload_id)
    @app.get('/api/v1/project-archives/uploads/{upload_id}')
    async def preview(upload_id:str):return JSONResponse(await run_in_threadpool(controller.work,service.preview,upload_id),headers={'Cache-Control':'no-store'})
    @app.get('/api/v1/project-archives/projects/{project_id}/transcript')
    async def transcript(project_id:str):
        value=await run_in_threadpool(controller.work,service.context,project_id)
        return JSONResponse(service.checked('Transcript',dict(sessions=value.get('transcript',[]))),headers={'Cache-Control':'no-store'})
    @app.api_route('/api/v1/project-archives/tasks/{operation_id}/download',methods=['GET','HEAD'])
    async def download(operation_id:str,request:Request):
        path=await run_in_threadpool(controller.work,service.download,operation_id)
        handle=await run_in_threadpool(service.files.read,path)
        handle.seek(0,2);size=handle.tell();handle.seek(0)
        filename=(await run_in_threadpool(controller.work,service.task,operation_id))['filename']
        headers={'Content-Disposition':"attachment; filename=\"OpenDirector-project.opendirector\"; filename*=UTF-8''"+quote(filename,safe=''),'Content-Length':str(size),'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'}
        if request.method=='HEAD':handle.close();return Response(headers=headers,media_type='application/zip')
        def chunks():
            try:
                while part:=handle.read(1024*1024):yield part
            finally:handle.close()
        return StreamingResponse(chunks(),media_type='application/zip',headers=headers)
