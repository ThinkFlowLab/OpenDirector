"""Binary transport and single HTTP byte ranges over verified immutable content."""
import re
import asyncio
from urllib.parse import quote

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response, StreamingResponse
from opendirector_contracts import ContractError

FILES='urn:opendirector:contracts:v1:files#/$defs/'


def same_origin(request):
    origin=request.headers.get('origin')
    if origin and origin not in request.app.state.host.allowed_origins(request.headers.get('host',''),request.url.scheme):
        raise ContractError('ORIGIN_REJECTED','Origin does not match the local host')


def byte_range(value,size):
    match=re.fullmatch(r'bytes=(\d*)-(\d*)',value)
    if match is None or not any(match.groups()) or size==0:raise ValueError('Unsatisfiable byte range')
    first,last=match.groups()
    if not first:
        suffix=int(last)
        if suffix<=0:raise ValueError('Empty suffix')
        return max(0,size-suffix),size-1
    start=int(first)
    end=min(int(last),size-1) if last else size-1
    if start>=size or end<start:raise ValueError('Out of range')
    return start,end


class ContentResponse(StreamingResponse):
    def __init__(self,verified,**options):
        self.content=verified
        super().__init__(**options)

    async def __call__(self,scope,receive,send):
        try:await super().__call__(scope,receive,send)
        finally:self.content.close()


def add_asset_preview_routes(app,runtime):
    # Queue derived-media requests before occupying the shared worker pool.
    # Large lists must leave workers available for foreground commands and reads.
    media_slots=asyncio.Semaphore(2)
    @app.get('/api/v1/projects/{project_id}/assets/{asset_id}/thumbnail')
    async def thumbnail(project_id:str,asset_id:str,request:Request):
        async with media_slots:
            data,key=await run_in_threadpool(app.state.host.work,runtime.thumbnails.read,project_id,asset_id)
        headers={'ETag':'"'+key+'"','Cache-Control':'private, no-cache','X-Content-Type-Options':'nosniff'}
        if request.headers.get('if-none-match')==headers['ETag']:return Response(status_code=304,headers=headers)
        return Response(data,media_type='image/png',headers=headers)

    @app.get('/api/v1/projects/{project_id}/assets/{asset_id}/waveform')
    async def waveform(project_id:str,asset_id:str,response:Response):
        response.headers['Cache-Control']='private, no-cache'
        async with media_slots:
            return await run_in_threadpool(app.state.host.work,runtime.waveforms.read,project_id,asset_id)

    @app.get('/api/v1/projects/{project_id}/assets/{asset_id}/video-frames')
    async def video_frames(project_id:str,asset_id:str):
        async with media_slots:
            data=await run_in_threadpool(app.state.host.work,runtime.video_frames.timing,project_id,asset_id)
        return runtime.nodes.catalog.validate(FILES+'VideoFramesResponse',data)

    @app.get('/api/v1/projects/{project_id}/assets/{asset_id}/frame')
    async def video_frame(project_id:str,asset_id:str,tick:int):
        async with media_slots:
            data,key=await run_in_threadpool(app.state.host.work,runtime.video_frames.preview,project_id,asset_id,tick)
        return Response(data,media_type='image/png',headers={'ETag':'"'+key+'"','Cache-Control':'private, no-cache'})



def add_asset_routes(app,runtime):
    add_asset_preview_routes(app,runtime)
    @app.post('/api/v1/projects/{project_id}/assets/archive')
    async def prepare_archive(project_id:str,request:Request):
        same_origin(request)
        if request.headers.get('content-type','').split(';',1)[0].strip().lower()!='application/json':
            raise ContractError('INVALID_ARGUMENT','Use application/json')
        from opendirector_contracts.catalog import loads
        options=runtime.assets.catalog.validate(FILES+'ArchivePrepareInput',loads(await request.body()))
        return await run_in_threadpool(app.state.host.work,runtime.archives.prepare,project_id,options)

    @app.api_route('/api/v1/projects/{project_id}/assets/archive/{token}',methods=['GET','HEAD'])
    async def download_archive(project_id:str,token:str,request:Request):
        verified=await run_in_threadpool(app.state.host.work,runtime.archives.open,project_id,token,head=request.method=='HEAD')
        headers={'Content-Type':'application/zip','Content-Disposition':'attachment; filename="materials.zip"',
            'Content-Length':str(verified if isinstance(verified,int) else verified.size),
            'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store'}
        if request.method=='HEAD':return Response(headers=headers)
        return ContentResponse(verified,content=verified.chunks(),headers=headers)

    add_asset_file_routes(app,runtime)


def add_asset_file_routes(app,runtime,*,allowed_kinds=None,check_publication=None):
    """Base file transport independent of thumbnail/waveform/video modules."""
    @app.post('/api/v1/projects/{project_id}/uploads')
    async def upload(project_id:str,request:Request,kind:str,name:str|None=None):
        same_origin(request)
        if allowed_kinds is not None and kind not in allowed_kinds:
            raise ContractError('CAPABILITY_UNAVAILABLE','Upload kind is not installed')
        if check_publication is not None:
            await run_in_threadpool(request.app.state.host.work,check_publication,project_id)
        length=request.headers.get('content-length')
        if length is not None:
            try:declared=int(length)
            except ValueError as error:raise ContractError('INVALID_ARGUMENT','Invalid Content-Length') from error
            if declared<0:raise ContractError('INVALID_ARGUMENT','Invalid Content-Length')
            if declared>runtime.assets.max_upload_bytes:raise ContractError('UPLOAD_TOO_LARGE','Upload exceeds the configured limit')
        work=request.app.state.host.work
        writer=await run_in_threadpool(work,runtime.assets.start_file_upload,project_id,name or '') if kind=='auto' else await run_in_threadpool(work,runtime.assets.start_upload,project_id,kind)
        try:
            async for chunk in request.stream():
                await run_in_threadpool(work,writer.write,chunk)
            return await run_in_threadpool(work,writer.finish)
        except BaseException:
            await run_in_threadpool(writer.abort)
            raise

    @app.delete('/api/v1/projects/{project_id}/uploads/{token}')
    async def discard(project_id:str,token:str,request:Request):
        same_origin(request)
        await run_in_threadpool(request.app.state.host.work,runtime.assets.discard_upload,project_id,token)
        return Response(status_code=204)

    @app.post('/api/v1/projects/{project_id}/assets/recovery')
    async def recover(project_id:str,request:Request):
        same_origin(request)
        if request.headers.get('content-type','').split(';',1)[0].strip().lower()!='application/json':
            raise ContractError('INVALID_ARGUMENT','Use application/json')
        from opendirector_contracts.catalog import loads
        options=runtime.assets.catalog.validate(FILES+'RecoveryOptions',loads(await request.body()))
        return await run_in_threadpool(request.app.state.host.work,runtime.assets.recover,project_id,runtime.commands,resume=options['resume'])

    @app.api_route('/api/v1/projects/{project_id}/assets/{asset_id}/content',methods=['GET','HEAD'])
    async def content(project_id:str,asset_id:str,request:Request,download:bool=False):
        verified=await run_in_threadpool(request.app.state.host.work,runtime.assets.open_content,project_id,asset_id)
        try:
            etag='"'+verified.fingerprint+'"'
            headers={'Accept-Ranges':'bytes','ETag':etag,'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-cache'}
            if download:
                name=re.split(r'[/\\]',verified.name or 'asset')[-1].replace('\r','').replace('\n','').replace('\0','').strip(' .') or 'asset'
                fallback=re.sub(r'[^A-Za-z0-9_.-]','_',name)
                headers['Content-Disposition']=f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(name,safe="")}'
            none_match=request.headers.get('if-none-match','')
            if any(tag.strip().removeprefix('W/') in (etag,'*') for tag in none_match.split(',')):
                verified.close()
                return Response(status_code=304,headers=headers)
            mime=verified.metadata['mimeType']
            if verified.metadata.get('encoding')=='utf-8':mime+='; charset=utf-8'
            headers.update({'Content-Type':mime,'Content-Length':str(verified.size)})
            if request.method=='HEAD':
                verified.close()
                return Response(headers=headers)
            start,end,status=0,verified.size-1,200
            requested=request.headers.get('range')
            if requested and request.headers.get('if-range',etag)==etag:
                try:start,end=byte_range(requested,verified.size)
                except ValueError:
                    verified.close()
                    headers['Content-Range']='bytes */'+str(verified.size)
                    headers['Content-Length']='0'
                    return Response(status_code=416,headers=headers)
                status=206
                headers['Content-Range']=f'bytes {start}-{end}/{verified.size}'
                headers['Content-Length']=str(end-start+1)
            response=ContentResponse(verified,content=verified.chunks(start,end-start+1),status_code=status,headers=headers)
            return response
        except BaseException:
            verified.close()
            raise
