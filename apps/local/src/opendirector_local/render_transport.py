"""Authenticated temporary MP4 attachment delivery over the ordinary local session."""
from urllib.parse import quote
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response
from .asset_transport import ContentResponse,byte_range


def add_render_routes(app,runtime):
    from fastapi import Request
    @app.api_route('/api/v1/projects/{project_id}/render-downloads/{job_id}/{token}',methods=['GET','HEAD'])
    async def download(project_id:str,job_id:str,token:str,request:Request):
        verified=await run_in_threadpool(app.state.host.work,runtime.jobs.output_consumer.downloads.open,project_id,job_id,token)
        headers={'Content-Type':'video/mp4','Content-Disposition':"attachment; filename=video.mp4; filename*=UTF-8''"+quote(verified.name),
            'Content-Length':str(verified.size),'Accept-Ranges':'bytes','X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store'}
        start,end,status=0,verified.size-1,200
        if value:=request.headers.get('range'):
            try:start,end=byte_range(value,verified.size)
            except ValueError:
                verified.close();return Response(status_code=416,headers={'Content-Range':f'bytes */{verified.size}'})
            headers.update({'Content-Range':f'bytes {start}-{end}/{verified.size}','Content-Length':str(end-start+1)});status=206
        if request.method=='HEAD':verified.close();return Response(headers=headers,status_code=status)
        return ContentResponse(verified,content=verified.chunks(start,end-start+1),headers=headers,status_code=status)
